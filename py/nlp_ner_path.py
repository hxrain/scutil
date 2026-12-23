import china_area_id
from nlp_ner_data import types
from nlp_ner_data import nt_tail_chars

# 数字序号基础模式
num_chars = {'零', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十',
             '壹', '贰', '仨', '肆', '伍', '陆', '陸', '柒', '捌', '玖', '拾',
             '幺', '两', '貮', '貳', '弍', '叁', '参',
             '0', '1', '2', '3', '4', '5', '6', '7', '8', '9'}
num_cn = num_chars.union({'百', '千', '仟', '万', '佰', '伯'})
num_zh = f'甲乙丙丁戊己庚辛壬癸丑寅卯辰巳午未申酉戌亥廿卅什'
num_re = rf'A-Z×&+○O\dIⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ{num_zh}{"".join(num_cn)}'


def is_num_str(s):
    """判断s是否为nu字符串"""
    for i, c in enumerate(s):
        if c in num_cn or (i == 0 and c == '第'):
            continue
        else:
            return False
    return True


def make_tags_txt(segs, txt, usetag=True, sep='|'):
    """根据组份分段列表segs和文本串txt,生成标记表达格式串"""
    rst = []
    for seg in segs:
        if usetag:
            tag = types.type(seg[2])[0][1] if seg[2] else 'X'
            t = f'{tag}:{txt[seg[0]:seg[1]]}'
        else:
            t = txt[seg[0]:seg[1]]
        rst.append(t)
    return sep.join(rst)


def find_right(segs, seg, offset, steps=3, tags=None):
    """从segs的offset开始向右探察,判断是否存在seg的紧邻分段
        返回值:=0未找到seg的粘连分段;>=1,包含offset在内第几个分段与seg有粘连
    """
    c = 0
    for idx in range(offset, len(segs)):
        nseg = segs[idx]
        c += 1
        if nseg[0] > seg[1] and c > steps:
            return 0
        if seg[0] < nseg[0] == seg[1] and (not tags or not nseg[2] or nseg[2] & tags):
            return c
    return 0


def find_left(segs, seg, offset, steps=3, can_cross=False, tags=None):
    """从segs的offset开始向左探察,判断是否存在seg的紧邻分段
        返回值:=0未找到seg的粘连分段;>=1,包含offset在内第几个分段与seg有粘连
    """
    if offset < 0 or offset >= len(segs):
        return 0
    c = 0
    for idx in range(offset, -1, -1):
        pseg = segs[idx]
        c += 1
        if pseg[1] < seg[0] and c > steps:
            return 0
        if can_cross:
            if seg[0] <= pseg[1] <= seg[1] and (not tags or not pseg[2] or pseg[2] & tags):
                return c
        else:
            if seg[0] == pseg[1] < seg[1] and (not tags or not pseg[2] or pseg[2] & tags):
                return c
    return 0


class tree_paths_t:
    """
        基于树状结构进行segs分段路径的最优寻径.
        核心结构有,segs路径列表,tree路径树,ends树的末端列表,用于回溯.
    """

    class node_t:
        """分段路径的节点类型,用于记录父子节点和路径积分"""

        def __init__(self):
            self.parent = None  # 当前节点的父节点,根节点为空
            self.childs = []  # 当前节点的所有子节点
            self.sidx = None  # 当前节点对应的分段索引
            self.score = (0, 0)  # 当前节点自身的评分
            self.total = (0, 0)  # 当前节点路径的整体评分
            self.deep = 0  # 当前节点路径的深度
            self.variance = 0  # 分段长度差累积

        def __repr__(self):
            return f"total: {self.total}, deep: {self.deep}, variance: {self.variance}"

    score_maps = {'X': 0, 'U': 5, 'A': 5, 'N': 6, 'H': 7, 'S': 8, 'Z': 8, 'O': 8, 'B': 9, 'M': 9, 'L': 9, }
    unchars = {'(', ')', '<', '>', '"', "'"}
    std_ns_tails = {'省', '市', '区', '州', '盟', '县', '乡', '镇', '村', }
    # NT尾缀单字特征集合
    ext_tail_chars = {'城', '店', '馆', '站', '庄', '市', '台', '行', '堂', '苑', '房', '铺', '间', '厅', '所', '院', '部', '委', '府', '办', '处', '矿', '厂', '场', '窑',
                      '社', '吧', '会', '汇', '廊', '轩', '阁', '点', '亭', '楼', '荘', '班', '局', '栈', '室', '棚', '寺', '摊', '舍', '库', '盟', '坞', '营', '舫', '宴',
                      '校', '斋', '队', '仓', '科', '宫', '床', '档', '户', '组', '区', '段', '圃', '堡', '挡', '莊', '都', '界', '埸', '港', '塘', '座', '邨', '庫', }

    def __init__(self):
        self.clear()

    def clear(self):
        self.root = tree_paths_t.node_t()
        self.ends = []

    @staticmethod
    def score(cache, seg, nseg, txt, nidx=None, segs=None, pidx=None):
        """根据seg与nseg前后两个分段的关系,计算nseg路径节点的积分,返回值:(奖励积分,惩罚扣分)"""
        if cache:
            cache_key = (seg[0], seg[1], nseg[0], nseg[1])
            r = cache.get(cache_key, None)
            if r:
                return r

        def left_break(segs, seg):
            """判断segs中seg左侧是否为断裂的"""
            sidx = None
            for idx in range(nidx - 1, -1, -1):
                if segs[idx] == seg:  # 先根据nidx前向查找seg对应的位置
                    sidx = idx
                    break
            assert sidx is not None
            if sidx == 0:
                return False
            return find_left(segs, seg, sidx - 1, can_cross=True) == 0

        def left_seg(segs, nidx, bes, tags, steps=3):
            """在segs分段列表中从nidx向前查找,位置列表bes是否存在tags类型分段"""
            if not segs:
                return False
            end = max(-1, -1 if nidx == steps else nidx - steps)
            for i in range(nidx, end, -1):
                seg = segs[i]
                if seg[0] < bes[0][0]:
                    return False
                if (seg[0], seg[1]) in bes and seg[2] & tags:
                    return True
            return False

        def right_seg(segs, nidx, bes, tags, steps=3):
            """在segs分段列表中从nidx向后查找,位置列表bes是否存在tags类型分段"""
            if not segs:
                return False

            for i in range(nidx, len(segs)):
                seg = segs[i]
                if seg[0] > bes[0][0]:
                    return False
                if (seg[0], seg[1]) in bes and seg[2] & tags:
                    return True
            return False

        def find_segs(segs, nidx, b, e, tags, steps=3):
            """在segs分段列表中从nidx向前或向后查找b或e的位置是否存在tags类型分段"""
            if not segs:
                return False
            end = max(-1, -1 if nidx == steps else nidx - steps)
            for i in range(nidx - 1, end, -1):
                seg = segs[i]
                if seg[0] < b:
                    break
                if seg[1] - seg[0] == 1:
                    continue
                if (seg[0] == b or seg[1] == e) and seg[2] & tags:
                    return True

            end = min(len(segs), nidx + steps)
            for i in range(nidx + 1, end):
                seg = segs[i]
                if seg[1] > e:
                    break
                if seg[1] - seg[0] == 1:
                    continue
                if (seg[0] == b or seg[1] == e) and seg[2] & tags:
                    return True

            return False

        # 根据分段类型得到积分标准
        txt_len = len(txt)

        def score_std(pseg, cseg):
            """根据前分段pseg与当前段cseg,分析得到cseg的基准分"""
            csegt = tree_paths_t.score_maps[types.tag(cseg[2])]
            cseg_len = cseg[1] - cseg[0]
            if cseg_len >= 6 and not cseg[2] & {types.NO, types.NM, types.NB}:
                return csegt + 1, cseg_len  # 足够长的特定类别分段,升分级
            elif nidx and cseg_len >= 5 and cseg[2] & {types.NZ, types.NS, types.NH} and find_segs(segs, nidx - 1, cseg[0], cseg[1], {types.NM, types.NO, types.NB}):
                csegt = tree_paths_t.score_maps['M']  # 含有MOB特征的分段,提高分值
                return csegt, cseg_len
            elif nidx and cseg_len == 4 and cseg[2] & {types.NZ, types.NS, types.NH} and find_segs(segs, nidx, cseg[0], cseg[1], {types.NM, types.NO, types.NB}):
                csegt = tree_paths_t.score_maps['M']  # 含有MOB特征的分段,提高分值
                return csegt, cseg_len
            elif nidx and cseg_len >= 4 and cseg[2] & {types.NM, types.NO, types.NB} and find_segs(segs, nidx - 1, cseg[0], cseg[1] - 1, {types.NM, types.NO, types.NB}):
                return csegt + 1, cseg_len  # 足够长的特定类别分段(错位涵盖MOB),升分级
            elif nidx and cseg_len >= 3 and cseg[2] & {types.NM, types.NO, types.NB} and txt[cseg[0]] in '园院堂店铺馆厂场摊部':
                return csegt + 2, cseg_len  # 足够长的特定类别分段(特殊前缀MOB),升分级
            elif nidx and cseg_len >= 4 and cseg[2] & {types.NN, types.NH} and not left_seg(segs, nidx - 1, [(cseg[0] - 1, cseg[1])], {types.NZ}):
                return csegt + 1, cseg_len  # 足够长的特定类别分段(错位涵盖NZ),升分级
            elif cseg_len >= 4 and cseg[2] & {types.NU} and txt[cseg[0]] != '新':
                return csegt + 2, cseg_len  # 足够长的特定类别分段,升分级
            elif nidx and cseg_len >= 4 and types.NZ in cseg[2] and txt[cseg[0]:cseg[0] + 2] == '园林':
                return csegt + 1, cseg_len
            elif nidx and cseg_len == 4 and cseg[0] >= 2 and types.NZ in cseg[2] and left_seg(segs, nidx - 1, [(cseg[0] - 1, cseg[0] + 2)], {types.NH}) and not right_seg(segs, nidx + 1, [(cseg[0], cseg[1] + 1)], {types.NZ}):
                return csegt + 1, cseg_len

            pseg_len = pseg[1] - pseg[0]
            pc_cross = pseg[1] - cseg[0]
            cseg_word = txt[cseg[0]:cseg[1]]
            aid = china_area_id.map_area_ids.get(cseg_word, {})

            def _is_city(aid):
                for id in aid:
                    if id % 100 == 0:
                        return True
                return False

            if cseg_len == 2 and _is_city(aid):
                return csegt + 1, cseg_len  # 较短的内置省市区县名称,升分级
            elif (cseg_len == 2 and nidx is not None and types.FS in cseg[2] and \
                  not right_seg(segs, nidx - 1, [(cseg[0], cseg[1] + 1), (cseg[0] - 1, cseg[1])], {types.NO, types.NM, types.NB, types.NS, types.NH}) and \
                  not find_segs(segs, nidx, cseg[1], cseg[1] + 2, {types.NZ})):
                return csegt + 1, cseg_len  # 较短的外置NHFS分段(在特定情况下),升分级
            elif (cseg_len >= 3 and aid and cseg_word[-2:] != '门市') or (cseg_len >= 4 and cseg_word[-2:] in {'县城', '市中', '镇区', '街道'}):
                return csegt + 2, cseg_len  # 较长的内置省市区县名称(排除特定地名),升分级

            if cseg_len >= 3 and types.FS in cseg[2] and not find_segs(segs, nidx, cseg[0], cseg[1] - 1, types.tags_NS):
                csegt += 1  # 被额外标注FS的NH类型,在不覆盖已有NS分段的时候,升分级
            elif nidx and cseg[2] & {types.NO, types.NM, types.NB} and (2 <= cseg_len <= 3 or cseg_word[:2] == '中心'):
                if not find_segs(segs, nidx, cseg[0] - 1, cseg[1], {types.NO, types.NM, types.NB}):
                    csegt += 1
            elif cseg_len == 3 and pc_cross == 1 and types.NZ in cseg[2]:
                csegt += 1
            elif cseg_len == 3 and pseg_len == 2 and pseg[1] == cseg[0] and cseg[2] & {types.NN, types.NH} and types.FS in pseg[2]:
                csegt += 1  # 前面的分段带有FS标记,则当前分段升分级
            elif cseg[2] & {types.NS, types.NH} and cseg_len >= 3 and (cseg_word[-1] in {'省', '市', '区', '州', '盟', '县', '乡', '镇'}):
                csegt += 1  # 带有完整地名尾缀特征字的分段,升分级
            elif cseg_len >= 2 and cseg[2] & {types.NN, types.NH, types.NA, } and cseg_word[-1] == '第' and cseg[1] < txt_len and txt[cseg[1]] in num_chars:
                csegt -= 3  # 弱化'第一'序数之前的交叉分段
            elif cseg_len >= 3 and cseg[2] & {types.NN, types.NA, } and china_area_id.map_area_ids.get(cseg_word[:-1], {}) and cseg_word[-1] in china_area_id.std_ns_tails:
                csegt -= 1  # "南京村",包含内置地名的NN,降级
            elif cseg[2] & {types.NA, types.NN}:
                if cseg_len == 2 and pc_cross == 1 and cseg_word[0] in tree_paths_t.std_ns_tails and cseg_word[1] not in num_chars:
                    csegt = tree_paths_t.score_maps['A'] - 1  # 弱化'镇英'等地名前缀双字词汇的标准分
                elif nidx and cseg_len == 2 and cseg_word[0] in tree_paths_t.std_ns_tails and left_seg(segs, nidx - 1, [(cseg[0] - 4, cseg[0] + 1), (cseg[0] - 3, cseg[0] + 1), (cseg[0] - 2, cseg[0] + 1)], types.tags_NS):
                    csegt -= 1
                elif cseg_len == 3 and find_segs(segs, nidx, cseg[0], cseg[1] - 1, types.tags_NH) and find_segs(segs, nidx, cseg[0] + 1, cseg[1], types.tags_NH):
                    csegt += 1
                elif cseg_len == 3 and find_segs(segs, nidx, cseg[0], cseg[1] - 1, {types.FS, types.NS}):
                    pass
                elif cseg_len >= 3 and cseg_word[-1] in tree_paths_t.ext_tail_chars:
                    csegt = tree_paths_t.score_maps['N'] + 1  # 强化'王七店'等NT尾缀特征三字词汇的标准分
            elif cseg[2] & {types.NZ, types.NH}:
                if cseg_len == 2 and types.NS in pseg[2] and cseg_word[0] in tree_paths_t.std_ns_tails:
                    csegt += 1  # "枣庄|市立",升分级
                elif cseg_len == 3 and cseg[0] >= 3 and find_segs(segs, nidx, cseg[0] + 1, cseg[1], {types.NZ}) and \
                        find_segs(segs, nidx, cseg[0] - 1, cseg[0] + 1, {types.NZ, types.NS, types.NH}) and find_segs(segs, nidx - 2, cseg[0] - 3, cseg[0] - 1, {types.NZ, types.NS, types.NH}):
                    # csegt = tree_paths_t.score_maps['N']  # NH和NZ的特定组合情况下,降分级
                    csegt -= 1
                elif cseg_len <= 3 and pseg[1] == cseg[0] and pseg_len >= 2 and pseg[2] & {types.NO, types.NM, types.NB} and left_seg(segs, nidx, [(pseg[0], cseg[0] + 1)], {types.NO, types.NM, types.NB}):
                    csegt += 1  # "小学|校园",升分级
            elif types.NU in cseg[2] and cseg_len >= 2:
                if cseg_word[0] == '第':
                    csegt += 2
            return csegt, cseg_len

        # 前导段
        pseg = segs[pidx] if pidx is not None else (seg[0], seg[0], types.tags_NA)

        # 计算前分段积分标准
        if cache is not None:
            k = (1, pseg[0], pseg[1], seg[0], seg[1])
            c = cache.get(k)
            if c is None:
                cache[k] = segt, seg_len = score_std(pseg, seg)
            else:
                segt, seg_len = c

            # 计算当前段积分标准
            k = (1, seg[0], seg[1], nseg[0], nseg[1])
            c = cache.get(k)
            if c is None:
                cache[k] = nsegt, nseg_len = score_std(seg, nseg)
            else:
                nsegt, nseg_len = c
        else:
            segt, seg_len = score_std(pseg, seg)
            nsegt, nseg_len = score_std(seg, nseg)

        ns = None  # 初始得分
        ds = 0  # 初始扣分
        if nseg[0] > seg[1]:  # 前后段分离
            ds = nseg[0] - seg[1]  # 间隔长度扣分
            if ds == 1 and txt[seg[1]] in tree_paths_t.unchars:
                ds = 0  # 特殊字符的空白间隔不扣分
            else:
                ds *= 3
            ns = nseg_len * nsegt  # 自身长度加分
        elif seg[1] > nseg[0]:  # 前后段交叉
            ts_len = nseg[1] - seg[0]  # 两段覆盖的总体长度
            cr_len = seg[1] - nseg[0]  # 两段相交部分的长度
            if cr_len >= 2:  # 特定重叠多字的情况
                if seg[2] & nseg[2] & {types.NZ, types.NN}:
                    ds = 0
                elif seg[2] & nseg[2] & {types.NH}:
                    ns = (nseg[1] - seg[1]) * nsegt - 1
                elif seg[2] & nseg[2] & {types.NS}:
                    ds = 1
                elif seg[2] & {types.NN, types.NH} and nseg[2] & {types.NZ, types.NH} and nseg[0] - seg[0] == 1 and txt[seg[0]] in {'新'}:
                    ds = 0
                elif seg[2] & {types.NU, } and nseg[2] & {types.NO, types.NB, types.NS}:
                    ds = 0
                    ns = nsegt * ts_len - seg_len * segt - 1
                elif seg[2] & {types.NA, types.NU, types.NN, types.NH} and nseg[2] & {types.NA, types.NU, types.NN, types.NH}:
                    ds = 0
                    ns = (nseg[1] - seg[1]) * nsegt - 1

                elif seg[2] & {types.NO, types.NM} and nseg[2] & {types.NO, types.NM}:
                    ds = 0
                elif nseg[2] & {types.NO, types.NB, types.NM}:
                    if nseg[0] - seg[0] == 1:
                        ns = (nseg[1] - seg[1]) * nsegt - 1
                    elif seg_len >= 4 and seg[2] & {types.NS}:
                        ns = nseg_len * nsegt - cr_len * segt
                else:
                    ds = cr_len * 2
            elif cr_len == 1:
                lseg = segs[nidx + 1] if segs and nidx + 1 < len(segs) else None
                if nseg_len == 2:
                    nword = txt[nseg[0]:nseg[1]]

                if {types.NS, types.NH} & seg[2] and nseg_len == 2 and nword in {'县城', '区域', '村中', '镇中', '市府', '街道', '镇郊', '市区', '镇区'}:
                    ds = 0  # 特定地名交叉合并,不扣分
                elif {types.NS, types.NH} & seg[2] and nseg_len == 2 and nword[1] in num_chars and nseg[2] & {types.NA, types.NN}:
                    ds = 2 if nidx is None else 0  # 在后期合并判断时,要求分隔开;在前期路径分析时,允许合并
                    ns = nsegt - 3  # 出现了弱化单字,少给分
                elif seg[2] & {types.NN, types.NH} and nseg[2] & {types.NN, types.NH}:
                    if seg[2] & nseg[2] & {types.NN}:
                        ds = 0  # NN&NN 或者 NH&NH,不扣分
                        ns = (nseg[1] - seg[1]) * nsegt - 2
                    elif seg[2] & nseg[2] & {types.NH}:
                        ds = 0  # NN&NN 或者 NH&NH,不扣分
                        ns = (nseg[1] - seg[1]) * nsegt - 4
                    else:
                        ds = 1 if nidx is None else 0
                        ns = nsegt * (nseg_len - 1) - 3
                elif seg[2] & {types.NA, types.NU} and nseg[2] & {types.NA, types.NU}:
                    ds = 0  # 特定双段相交不扣分:NU&NU,NU&NA,NA&NA
                    ns = ts_len * nsegt - seg_len * segt
                elif nseg_len == 2 and seg[2] & {types.NH, types.NZ, types.NS, types.NO, types.NB, types.NM} and nseg[2] & {types.NA, types.NU, types.NN} and nword[1] in num_chars:
                    ds = 1
                elif ts_len <= 6 and seg[2] & {types.NA, types.NN, types.NU} and nseg[2] & {types.NA, types.NN, types.NU}:
                    ds = 0  # 特定双段相交不扣分:(NA,NU,NN)&(NA,NU,NN)
                    ns = (nseg_len - 1) * nsegt - 1
                elif 3 <= ts_len <= 4 and (types.NU in seg[2] or (seg[2] & {types.NA, types.NN, types.NH} and txt[seg[0]] in num_chars)) and nseg[2] & {types.NB, types.NO, }:
                    ds = 0  # 特定双段相交不扣分:NU&(NB,NO)
                    if nidx is None and (txt[nseg[0]] in {'分'} or types.NA in seg[2]):
                        ds = 2  # 后期合并时,特殊情况要求分开
                    if types.NO in nseg[2]:
                        ns = nsegt * ts_len - seg_len * segt - 5
                    elif types.NB in nseg[2] and right_seg(segs, nidx, [(nseg[1] - 1, nseg[1] + 2), (nseg[1] - 1, nseg[1] + 3)], {types.NO, types.NM, types.NB}):
                        ns = nsegt * ts_len - seg_len * segt - 4
                    else:
                        ns = nsegt * ts_len - seg_len * segt - 2
                elif nseg_len == 2 and seg[2] & {types.NN, types.NH, types.NS} and nseg[2] & {types.NO, } and (txt[nseg[0]] in {'东', '南', '西', '北'} or nword in {'县委'}):
                    ds = 0
                    ns = nsegt * ts_len - seg_len * segt
                elif ts_len >= 3 and seg[2] & {types.NU} and nseg[2] & {types.NS} and txt[nseg[0]] in num_cn:
                    ds = 1  # 特定双段相交:NU&(NS) 且 NS的首字是数字
                elif nidx and nidx > 2 and seg[0] and nseg_len >= 3 and left_break(segs, seg) and txt[seg[0] - 1] not in tree_paths_t.unchars:
                    ds = 0  # 特殊情况:seg与nseg相交,而seg的前面是未知分段,则尽量保留更长的nseg分段
                    ns = nseg_len * nsegt
                elif seg[2] & {types.NO, types.NM} and nseg_len == 2 and not nseg[2] & {types.NO, types.NM, types.NB} and not left_seg(segs, nidx, [(seg[0], seg[1] - 1)], {types.NM, types.NO, types.NB}) and nidx == len(segs) - 1:
                    ds = 0  # 存在干扰的情况下,如果:"研究室|室室",相交不扣分,但降低nseg得分
                    ns = (nseg_len - 1) * nsegt - 1
                elif types.NS in seg[2] and nseg_len == 2 and nword[0] == nword[1] and nword[0] in tree_paths_t.std_ns_tails:
                    # 市市/村村/镇镇...,可以交叉合并:泊头市|市市
                    ds = 2 if nidx is None else 0  # 在后期合并判断时,要求分隔开;在前期路径分析时,允许合并
                    ns = nsegt - 1  # 出现了弱化单字,少给分
                elif types.NS in seg[2] and nseg_len == 2 and nword[0] in tree_paths_t.std_ns_tails and nseg[2] & {types.NN, types.NA}:
                    if nidx is None:
                        ds = 2  # 在后期合并判断时,要求分隔开;在前期路径分析时,允许合并
                    elif find_right(segs, nseg, nidx + 1, tags={types.NM, types.NO, types.NB}):
                        ds = 0
                        ns = nsegt - 2  # 特定交叉单字少给分
                    else:
                        ds = 1  # '龙镇|镇英'后面不是MOB,扣分
                        ns = nsegt - 3  # 特定交叉单字少给分
                elif 2 <= nseg_len <= 5 and seg_len == 2 and seg[2] & {types.NU, types.NA, types.NN, types.NH} and nseg[2] & {types.NO, types.NM}:
                    ds = 2 if nidx is None else 0  # 在后期合并判断时,要求分隔开;在前期路径分析时,允许合并
                    if txt[seg[0]] in num_chars:
                        ns = nseg_len * nsegt - seg_len * segt + 3
                    elif nseg_len <= 3:
                        ns = nseg_len * nsegt - seg_len * segt + 2
                    else:
                        ns = nseg_len * nsegt - seg_len * segt + 1
                elif nseg_len >= 2 and seg_len == 2 and seg[2] & {types.NA, types.NN, types.NH} and nseg[2] & {types.NZ, types.NS}:  # and txt[seg[0]] in num_chars:
                    if txt[nseg[1] - 1] in tree_paths_t.std_ns_tails:
                        ds = 2 if nidx is None else 0  # 在后期合并判断时,要求分隔开;在前期路径分析时,允许合并且保留完整区划名称.
                    else:
                        ds = 2 if nidx is None else 1  # 在后期合并判断时,要求分隔开;在前期路径分析时,轻度扣罚
                    ns = nseg_len * nsegt - segt - 4
                    # ns = nseg_len * nsegt - 2 * segt + 1
                else:
                    ds = 3  # 其他情况
            elif seg[2] & {types.NM, types.NO, types.NB}:
                ds = cr_len * 4  # 尾缀分段不应该被交叉,扣分多一些
            else:
                # 其他相交情况,扣分
                ds = cr_len * 3

            if ns is None:  # 交叉情况最后兜底,统一计算交叉分段得分
                ns = (nseg[1] - seg[1]) * nsegt  # 前后相交,仅计算后段剩余部分
        else:  # 前后相邻
            if nseg_len == 1 and seg_len <= 4 and types.NO in nseg[2] and pseg[1] <= seg[0]:
                # 前段非交叉,当前段单字尾缀合并的时候,重新整体计算
                if seg[2] & {types.NA, types.NU} and txt[seg[1] - 1] == '分':
                    ns = None
                else:
                    ns = (nseg[1] - seg[0]) * nsegt - seg_len * segt
            elif nseg_len == 2 and nseg[2] & {types.NO, types.NM} and txt[seg[0]] in num_chars and left_seg(segs, nidx, [(nseg[0] - 1, nseg[1])], {types.NO, types.NM}):
                ns = nseg_len * nsegt + 2  # 七彩|花坊,彩花坊,让前者出线
            elif seg_len <= 2 and (txt[nseg[0]] in tree_paths_t.std_ns_tails and txt[nseg[0]:nseg[0] + 2] not in {'市场', '市政'}) and not nseg[2] & {types.NO, types.NM, types.NB}:
                if left_seg(segs, nidx, [(seg[0], nseg[0] + 1)], types.tags_NS):
                    if nseg[2] & {types.NH, }:
                        ds = 1  # '迎泽|区羲',模式不推荐; '迎泽区|区羲'模式允许
                    if nseg[2] & {types.NA, types.NN, }:
                        ds = 2
                else:
                    ns = nseg_len * nsegt - 4

            if ns is None:
                ns = nseg_len * nsegt  # 正常情况,给出完整的后段积分

        if cache:
            cache[cache_key] = (ns, ds)
        return ns, ds

    @staticmethod
    def _take_first(offset, segs):
        """从segs的offset开始,查找与之相同起点的节点对应的索引列表"""
        head = segs[offset][0]
        rst = [offset]
        c = 0
        for idx in range(offset + 1, len(segs)):
            if segs[idx][0] == head:
                rst.insert(0, idx)
                c = 0
            elif c > 3:
                break
            c += 1
        return rst

    @staticmethod
    def _take_nexts(pos, segs):
        """基于segs分段列表的pos节点索引,查找pos后的所有粘连分段.返回值:[]分段列表"""
        rst = []
        seg = segs[pos]
        c = 0
        for idx in range(pos + 1, len(segs)):  # 从pos索引向后查找可达分段
            nseg = segs[idx]
            c += 1
            if nseg[0] > seg[1] and c > 3:
                break  # 多次向后试探,遇到分离的分段则停止尝试
            if seg[0] < nseg[0] <= seg[1] and nseg[1] > seg[1]:
                rst.insert(0, idx)  # 遇到与当前分段相交或相连的分段,则倒序(长段在前)记录其索引
                c = 0

        if not rst:
            while pos < len(segs) - 1:
                nseg = segs[pos + 1]  # 上述过程未找到后续分段,则尝试查找分离的后段
                if nseg[0] > seg[0] and nseg[1] > seg[1]:
                    rst = tree_paths_t._take_first(pos + 1, segs)
                    break
                pos += 1

        return rst

    @staticmethod
    def _min_paths(pos, segs):
        """分析segs分段列表从pos节点开始,其后面可选的最短路径"""
        segs_len = len(segs)

        def find_right_max(seg, begin, maxsteps=3):
            """查找在seg右侧与seg相交或相邻的最大分段"""
            rst = None
            step = 0
            for i in range(begin, segs_len):  # 从指定位置向后查找可能存在的相邻分段
                nseg = segs[i]
                if nseg[0] > seg[1]:
                    step += 1
                    if step >= maxsteps:
                        break
                    else:
                        continue
                elif nseg[0] == seg[0]:
                    continue

                if rst is None or (nseg[0] >= segs[rst][0] and nseg[1] >= segs[rst][1]):
                    rst = i
                    step = 0

            if rst is None and begin < segs_len:
                bseg = segs[begin]
                for i in range(begin + 1, segs_len):
                    nseg = segs[i]
                    if nseg[0] > bseg[0]:
                        break
                    if rst is None or nseg[1] > segs[rst][1]:
                        rst = i
            return rst

        next = find_right_max(segs[pos], pos + 1)
        rst = [pos]
        while next:
            rst.append(next)
            next = find_right_max(segs[next], next + 1)
        return rst

    def _drop_path(self, txt, segs, pnode, pseg, nseg):
        """检查当前路径是否需要被放弃"""
        if pnode.parent is None:
            return False
        if pnode.parent.sidx is not None:
            fseg = segs[pnode.parent.sidx]
            if fseg[1] == nseg[0]:
                if fseg[0] < pseg[0] < fseg[1] and nseg[0] < pseg[1] < nseg[1]:
                    return True  # 出现了pseg被fseg和nseg完整涵盖的情况,放弃当前路径
        return False

    def _loop(self, cache, txt, segs, pnode, badlimit=5):
        """核心方法,进行深度优先遍历,构建有效的路径树"""
        pseg = segs[pnode.sidx]
        nexts = tree_paths_t._take_nexts(pnode.sidx, segs)
        if not nexts:  # 没有后续节点了,当前节点就是本路径的终点,记录当前结果
            txtl = len(txt)
            if not self.ends or pseg[1] == txtl or (pseg[1] == txtl - 1 and txt[-1] in {'(', ')', "'", '"'}):
                if self.ends and self.ends[-1].total[1] >= badlimit:
                    self.ends.pop(-1)  # 如果之前存在着临时的坏结果,则丢弃
                self.ends.append(pnode)
            return

        def calc_variance(pseg, nseg):
            '''计算两个分段的均衡度'''
            if pseg[1] <= nseg[0]:  # 前后两段相连或分离
                return abs((nseg[1] - nseg[0]) - (pseg[1] - pseg[0]))
            elif pseg[1] - nseg[0] >= 2:  # 前后两段交叉多字
                return 0
            else:  # 前后两段交叉单字
                return abs((nseg[1] - nseg[0]) - (pseg[1] - pseg[0])) + 1

        for nidx in nexts:
            nseg = segs[nidx]
            score = tree_paths_t.score(cache, pseg, nseg, txt, nidx, segs, pnode.parent.sidx)  # 当前路径节点分
            total = (pnode.total[0] + score[0], pnode.total[1] + score[1])
            if total[1] >= badlimit and len(self.ends) >= 1:
                continue  # 发现继续走下去惩罚积分较大,则当前路径被剪枝放弃
            if self._drop_path(txt, segs, pnode, pseg, nseg):
                continue  # 出现了无效匹配的情况,放弃当前路径segs = {list: 15} [(0, 2, {('NS', 146), ('NS3', 143)}), (0, 3, {('NN', 133)}), (2, 4, {('FS', 10), ('NH', 149)}), (3, 5, {('NH', 149)}), (4, 6, {('NZ', 150)}), (5, 7, {('NN', 133)}), (4, 8, {('NM', 154)}), (6, 8, {('NM', 154)}), (7, 9, {('NN', 133)}), (8, 10, {('NN', 133)})… View
            if self.ends:
                lnode = self.ends[-1]  # 已经存在的最新端点
                if total[1] > lnode.total[1] + 2:
                    continue  # 路径走到中间的时候扣分已经大于存在的结果了,那么剩余路径不用尝试了
                if pnode.deep + 1 > lnode.deep and total[0] + 2 < lnode.total[0]:
                    continue  # 路径深度大于已有结果,且总分也小于它,则放弃当前路径
                if len(self.ends) >= 3 and self.ends[-1].total[1] == 0:
                    mins = pnode.deep + len(tree_paths_t._min_paths(nidx, segs))
                    if mins - self.ends[2].deep >= 4:
                        return  # 已经存在足够的短结果了,则再出现更深的可能结果,不要了.

            node = tree_paths_t.node_t()  # 生成当前节点
            node.sidx = nidx  # 记录当前节点对应的分段索引
            node.parent = pnode  # 记录父节点
            node.deep = pnode.deep + 1  # 当前路径节点的深度
            node.score = score  # 当前路径节点积分
            node.total = total  # 路径总分
            node.variance = pnode.variance + calc_variance(pseg, nseg)  # 累积分段长度差
            pnode.childs.append(node)  # 记录当前节点
            self._loop(cache, txt, segs, node)  # 深度遍历新节点路径

    @staticmethod
    def _filter_deep(ends, segs):
        """按路径 得分/深度/扣分/均匀性/尾缀位置等综合因素,分析候选结果"""

        def path_mob(end, segs):
            """检查当前端点end所对应路径,是否存在MOB分段.返回值:MOB分段的深度,不存在为-1"""
            node = end
            while node.parent is not None:
                seg = segs[node.sidx]
                if seg[2] & {types.NM, types.NO, types.NB}:
                    return node.deep
                node = node.parent
            return -1

        grps = {}
        # 先根据总分进行分组筛选,每组中只保留深度最小的节点
        for i, node in enumerate(ends):
            score = node.total[0]
            if score not in grps:
                # 记录信息: (ends索引,路径深度,路径扣分)
                grps[score] = [(i, node.deep, node.total[1])]
            else:
                grp = grps[score]
                pnode = ends[grp[-1][0]]  # 记录的前一个节点对象
                pseg_is_mob = segs[pnode.sidx][2] & {types.NM, types.NO, types.NB}  # 判断前面的节点是否为mob类型
                if (pseg_is_mob and node.deep > grp[-1][1]) or node.total[1] > grp[-1][2]:
                    continue  # 同分节点:更深的丢弃;扣分更多的丢弃
                if node.deep < grp[-1][1]:
                    grp.pop(-1)  # 遇到更浅的,将原结果丢弃
                grp.append((i, node.deep, node.total[1]))  # 记录新结果

        # 再根据深度进行分组筛选
        tops = {}
        for score in grps:
            grp = grps[score]
            for i, deep, _ in grp:
                node = ends[i]
                # 重新记录节点信息:(ends索引,总分,扣分,mob深度,总深度,均衡量)
                if deep not in tops:
                    tops[deep] = [(i, *node.total, path_mob(node, segs), deep, node.variance)]
                else:
                    tops[deep].append((i, *node.total, path_mob(node, segs), deep, node.variance))

        bad = None
        cands = []
        deeps = sorted(tops.keys())

        def _has_mob(ts):
            for td in ts:
                if td[3] > 0:
                    return True
            return False

        # 按深度分组进行组内筛选
        for deep in deeps:
            ts = tops[deep]  # 得到当前深度下的节点信息列表
            tss = len(ts)
            # 排序规则: MOB深度/扣分少/有效分高/分段均衡
            if tss > 1:
                ts = sorted(ts, key=lambda t: (t[3], 0 - t[2], t[1] - t[2], 0 - t[5]), reverse=True)

            has_mob = _has_mob(ts)  # 判断当前深度下的结果中,是否存在mob尾缀

            # 尝试记录当前深度下的第一个候选结果
            td = ts[0]
            if (tss == 1 and td[2] == 0) or not has_mob or td[3] > 0:
                # (单结果且未扣分 or 不存在MOB or 当前是MOB)
                cands.append(td)  # 保留当前深度下的有效最优结果

            # 尝试记录当前深度下的第二个候选结果
            if tss > 1:
                td1 = ts[1]
                if td1[1] - td[1] >= 4 or (td1[1] > td[1] and td1[2] <= td[2]):
                    cands.append(td1)

            if bad is None:
                bad = ts[0]  # 记录最短深度上的首个路径,作为次优结果

        if not cands:  # 不存在最优后续结果,直接返回最短深度上的次优结果
            return [ends[bad[0]]]

        rst = []
        # 排序筛选第一候选, 排序规则: 深度小/扣分少/有效分高/更均衡
        cands = sorted(cands, key=lambda t: (0 - t[4], 0 - t[2], t[1] - t[2], 0 - t[5]), reverse=True)
        rst.append(ends[cands[0][0]])  # 记录第一候选
        if len(cands) == 2:
            rst.append(ends[cands[1][0]])  # 记录第二候选
        elif len(cands) >= 3:
            cands.pop(0)
            # 筛选第二候选,排序规则: 深度小/有效分高/更均衡
            cands = sorted(cands, key=lambda t: (0 - t[4], t[1] - t[2], 0 - t[5]), reverse=True)
            rst.append(ends[cands[0][0]])  # 记录第二候选
        return rst

    def _take(self, rst, txt, segs, showdbg=None):
        """根据末端列表选取并构造最优路径结果rst,作为最终结果"""
        if showdbg is not None:
            # 调试输出全部备选路径
            showdbg.on_pre(txt, segs, self.ends)

        # 按路径 得分/深度/扣分/均匀性/尾缀位置等综合因素,筛选备选结果
        rst_ends = self._filter_deep(self.ends, segs)

        if showdbg is not None:
            # 调试输出备选结果
            showdbg.on_filtered(txt, segs, rst_ends)

        def _cmp(e0, e1):
            """判断两条路径,有条件的选取更深但更优的结果"""
            n0 = segs[e0.sidx]
            n1 = segs[e1.sidx]

            if e1.total[1] == 0 and e1.deep <= e0.deep + 1:  # 第二候选无扣分
                if e1.total[0] - e0.total[0] >= 5:
                    return e1  # 第二候选评分比第一候选大很多,选第二个

                if e1.total[0] + 4 >= e0.total[0] and n0[2] & {types.NA, types.NN, types.NS} and n1[2] & {types.NO, types.NB, types.NM}:
                    return e1  # 第一候选不是MOB但第二候选是,选第二个

            if e1.total[1] <= 2 and e1.deep <= e0.deep:  # 第二候选有扣分,但更短
                if e1.total[0] - e0.total[0] >= 6 and n0[2] & {types.NA, types.NS, types.NO} and n1[2] & {types.NO, types.NM}:
                    return e1  # 但第二候选分值很高,选第二个

            if e1.total[1] <= 1 and e1.deep <= e0.deep + 1:  # 第二候选有扣分,也更长
                if e1.total[0] - e0.total[0] >= 9:
                    return e1  # 第二候选评分比第一候选大很多,选第二个

            return e0

        # 选取最终的路径结果
        if len(rst_ends) > 1:
            node = _cmp(rst_ends[0], rst_ends[1])
        else:
            node = rst_ends[0]

        if showdbg is not None:
            # 调试输出选定结果
            showdbg.on_take(txt, segs, node)

        # 根据最优路径的端点逆向重构完整的分段结果
        while node.parent is not None:
            rst.insert(0, segs[node.sidx])
            node = node.parent
        return rst

    def find(self, txt, segs, showdbg=None, rst=None):
        """基于文本txt的分段匹配列表segs,查找最优路径结果rst"""
        if not txt or not segs:
            return []
        if len(segs) == 1:
            if rst is None:
                return list(segs)
            rst.extend(segs)
            return rst

        cache = {(0, 0, 0, 0): (0, 0)}
        nexts = tree_paths_t._take_first(0, segs)
        seg = (0, segs[nexts[0]][0], types.tags_NA)
        for nidx in nexts:
            nseg = segs[nidx]
            node = tree_paths_t.node_t()  # 生成当前节点
            node.sidx = nidx  # 记录当前节点对应的分段索引
            node.deep = self.root.deep + 1
            node.parent = self.root  # 记录根节点
            node.total = node.score = self.score(cache, seg, nseg, txt, nidx, segs)  # 路径节点分
            self.root.childs.append(node)  # 记录当前节点
            self._loop(cache, txt, segs, node)  # 深度遍历新节点路径

        if rst is None:
            rst = []
        return self._take(rst, txt, segs, showdbg)  # 提取最终结果


def find_nt_paths(txt, segs, dbg=None, rst=None, splen=10):
    """从segs匹配结果列表中,查找构造nt名称的最佳路径rst"""
    trees = tree_paths_t()
    if len(segs) <= splen:  # 不是特别长的分段,可以直接解析.
        return trees.find(txt, segs, dbg, rst)

    def split_nt_paths(segs, splen):
        """拆分过长的nt路径,避免寻径递归性能低下"""
        sl = len(segs)

        def _find_next(pos, n, typ):
            """在segs的pos之后的n个节点内查找typ类型的分段.返回值:新的pos,或-1未找到"""
            r = -1
            for i in range(pos, min(pos + n, sl)):
                pseg = segs[i - 1] if i else None
                if pseg and pseg[1] < segs[i][0]:
                    return r  # 出现了断裂的分段
                if segs[i][2] & typ:
                    r = i
            return r

        def _find_segs(bpos, nlen=4):
            epos = bpos
            while epos < sl:
                seg = segs[epos]
                if epos:  # 先判断是否断裂
                    ppos = epos - 1
                    pseg = segs[ppos]
                    if pseg[1] < seg[0] and not find_left(segs, seg, epos - 2, can_cross=True):
                        return epos  # 出现了断裂的分段

                if epos - bpos >= splen:  # 再判断是否过长
                    if epos + 1 < sl:
                        nseg = segs[epos + 1]
                        if find_left(segs, nseg, epos - 1, 4, True) or (seg[1] == nseg[0] and nseg[2] & {types.NM, types.NO, types.NB}) or seg[2] & {types.NU, types.NA}:
                            epos += 1
                            continue
                        if nseg[0] < seg[1] and seg[1] - seg[0] <= 3 and not seg[2] & {types.NZ, types.NM}:
                            epos += 1
                            continue

                    return epos + 1

                if seg[2] & {types.NM, types.NO, types.NB}:  # 判断是否为特征尾缀
                    next = _find_next(epos + 1, nlen, {types.NM, types.NO, types.NB})
                    if next == -1:
                        if epos + 1 < sl and find_left(segs, segs[epos + 1], epos - 1, can_cross=True):
                            epos += 1
                            continue
                        return epos + 1
                    elif next == epos + 1:
                        if segs[next][0] <= seg[1]:
                            epos += 1
                            continue
                        return epos + 1
                    else:
                        epos = next
                        continue

                epos += 1
            return sl

        rst = []
        bpos = 0
        epos = 0
        while epos < sl:
            epos = _find_segs(bpos + 1)
            rst.append((bpos, epos))
            bpos = epos
        return rst

    # 长分段,进行必要的拆分处理,避免深度递归耗尽内存.
    sps = split_nt_paths(segs, splen)
    sps_size = len(sps)
    if sps_size == 1:
        return trees.find(txt, segs, dbg, rst)

    def skip(lseg, subs):
        """基于rst[-1]与subs的首部进行拼接调整"""
        ri = find_right(subs, lseg, 0, 4)
        if ri == 1:
            return
        elif ri == 0:
            while subs:
                seg = subs[0]
                if lseg[0] <= seg[0] and seg[1] <= lseg[1]:
                    subs.pop(0)  # 如果新段的首部完全被旧段的尾部包含,则丢弃
                else:
                    return
            return
        for i in range(ri - 1):
            subs.pop(0)

    def find_maxpos(idxlst):
        """在分段索引列表idxlst中,查找文本偏移最大的位置"""
        pos = segs[idxlst[1] - 1][1]
        for i in range(idxlst[1] - 2, idxlst[0], -1):
            p = segs[i][1]
            if p > pos:
                pos = p
            else:
                break
        return pos

    if rst is None: rst = []
    for i, idxlst in enumerate(sps):  # 对多个分段分别进行路径筛选,避免过长分段列表导致递归过深,性能下降
        stxt = txt[:find_maxpos(idxlst)]
        subs = segs[idxlst[0]:idxlst[1]]
        if rst:
            skip(rst[-1], subs)
        rst.extend(trees.find(stxt, subs, dbg))  # 记录每个分段中的最佳路径结果
        trees.clear()
    return rst

# segs = [(0, 2, {('NS', 146), ('NS2', 144)}), (1, 3, {('NN', 133)}), (2, 4, {('NN', 133)}), (2, 5, {('NN', 133)}), (3, 5, {('NA', 132)}), (4, 6, {('NN', 133)}), (5, 7, {('NN', 133)}), (6, 8, {('NN', 133)}), (7, 9, {('NN', 133)}), (7, 10, {('NO', 135)}), (8, 10, {('NO', 135)}), (9, 11, {('NN', 133)}), (10, 12, {('NZ', 150)}), (12, 16, {('NM', 154)}), (16, 18, {('NA', 132)}), (18, 24, {('NU', 134)}), (18, 25, {('NO', 135)}), (19, 21, {('NA', 132)}), (22, 24, {('NA', 132)}), (24, 25, {('NO', 135)})]
# txt = '南充嘉宝堂正红大药房连锁有限公司南部第一百四十六店'
# find_nt_paths(txt, segs)
