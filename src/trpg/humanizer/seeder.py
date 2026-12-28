"""程序化开局种子生成器（Tracery 文法引擎、文法静态检查与八大中文跑团原型）。"""

import random
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

# -------------------- 输出模型 --------------------


class ProceduralSeedResult(BaseModel):
    """程序化开局种子生成结果，含锁定背景、开场场景、悬念预填充与绑定变量表。"""

    archetype_id: str = Field(..., description="选用的开局原型 ID")
    archetype_label: str = Field(..., description="开局原型中文名称")
    ruleset: str = Field(..., description="适配规则集 ID")
    seed_used: int = Field(..., description="实际使用的随机种子")
    pinned_context: str = Field(..., description="锁定背景摘要（共享实体已展开）")
    opening_scene: str = Field(..., description="开场场景叙述")
    cliffhanger_prefill: str = Field(..., description="符合叙事边界的悬念半句预填充")
    bound_vars: Dict[str, str] = Field(
        default_factory=dict, description="本次生成绑定的跨段一致变量表"
    )


# -------------------- Tracery 修饰器 --------------------


def _mod_capitalize(val: str) -> str:
    """首字母大写修饰器（.capitalize）。"""
    if not val:
        return val
    return val[0].upper() + val[1:]


def _mod_plural(val: str) -> str:
    """英文名词复数修饰器（.s）。"""
    if not val:
        return val
    lower = val.lower()
    if lower.endswith(("s", "x", "z", "ch", "sh")):
        return val + "es"
    if len(val) >= 2 and lower.endswith("y") and lower[-2] not in "aeiou":
        return val[:-1] + "ies"
    return val + "s"


def _mod_article(val: str) -> str:
    """英文不定冠词修饰器（.a）。"""
    stripped = val.strip()
    if not stripped:
        return val
    article = "an" if stripped[0].lower() in "aeiou" else "a"
    return f"{article} {stripped}"


_MODIFIERS: Dict[str, Any] = {
    "capitalize": _mod_capitalize,
    "s": _mod_plural,
    "a": _mod_article,
}


# -------------------- Tracery 文法引擎 --------------------

_BIND_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class TraceryEngine:
    """轻量确定性 Tracery 风格文法展开引擎。

    特性：
    - 支持 `#symbol#` 递归展开与 `.capitalize` / `.s` / `.a` 修饰器；
    - 支持 `[var:#rule#]` 绑定变量：渲染结果中自动剥离，写入 `bound_vars` 并跨多次 `expand` 共享；
    - 支持同一引擎实例内按规则键**无放回抽样**（耗尽后重洗并避开首尾连抽）；
    - 内置最大递归深度保护（`max_depth=32`），防止自递归死循环。
    """

    def __init__(
        self,
        rules: Dict[str, List[str]],
        seed: Optional[int] = None,
        *,
        max_depth: int = 32,
    ) -> None:
        self.rules: Dict[str, List[str]] = {k: list(v) for k, v in (rules or {}).items()}
        self.max_depth: int = max(1, int(max_depth))
        self._rng: random.Random = random.Random(seed)
        self.bound_vars: Dict[str, str] = {}
        self._pools: Dict[str, List[int]] = {}
        self._last_picked: Dict[str, int] = {}

    def _draw_without_replacement(self, symbol: str) -> str:
        """从指定规则中无放回抽取一个候选模板。"""
        options = self.rules.get(symbol, [])
        if not options:
            return ""
        if len(options) == 1:
            return options[0]

        pool = self._pools.get(symbol)
        if not pool:
            pool = list(range(len(options)))
            self._rng.shuffle(pool)
            # 耗尽重洗后若栈顶与上次抽中项相同，则与底端交换，避免边界连抽重复
            last_idx = self._last_picked.get(symbol)
            if last_idx is not None and pool[-1] == last_idx:
                pool[0], pool[-1] = pool[-1], pool[0]
            self._pools[symbol] = pool

        chosen_idx = pool.pop()
        self._last_picked[symbol] = chosen_idx
        return options[chosen_idx]

    def _apply_modifiers(self, value: str, modifiers: List[str]) -> str:
        """依次应用修饰器链。"""
        current = value
        for mod_name in modifiers:
            fn = _MODIFIERS.get(mod_name)
            if fn is not None:
                current = fn(current)
        return current

    def _resolve_token(self, token: str, depth: int) -> str:
        """解析 `#symbol.mod1.mod2#` 标记。"""
        parts = token.split(".")
        base = parts[0].strip()
        mods = [m.strip() for m in parts[1:] if m.strip()]

        if base in self.bound_vars:
            raw_val = self.bound_vars[base]
        elif base in self.rules:
            picked = self._draw_without_replacement(base)
            raw_val = self._expand_impl(picked, depth + 1)
        else:
            return f"#{token}#"

        return self._apply_modifiers(raw_val, mods)

    def _expand_impl(self, template: str, depth: int) -> str:
        """内部递归展开实现。"""
        if not template:
            return ""
        if depth >= self.max_depth:
            return ""

        out: List[str] = []
        n = len(template)
        i = 0

        while i < n:
            ch = template[i]

            # 1. 解析 [var:#rule#] 绑定动作
            if ch == "[":
                end_idx = self._find_matching_bracket(template, i)
                if end_idx != -1:
                    inner = template[i + 1 : end_idx]
                    colon_idx = inner.find(":")
                    if colon_idx > 0:
                        var_name = inner[:colon_idx].strip()
                        val_expr = inner[colon_idx + 1 :]
                        if _BIND_KEY_RE.match(var_name):
                            self.bound_vars[var_name] = self._expand_impl(val_expr, depth + 1)
                            i = end_idx + 1
                            continue
                out.append(ch)
                i += 1
                continue

            # 2. 解析 #symbol.mod# 展开标记
            if ch == "#":
                next_hash = template.find("#", i + 1)
                if next_hash != -1:
                    token = template[i + 1 : next_hash]
                    if token:
                        out.append(self._resolve_token(token, depth))
                        i = next_hash + 1
                        continue
                out.append(ch)
                i += 1
                continue

            out.append(ch)
            i += 1

        return "".join(out)

    @staticmethod
    def _find_matching_bracket(text: str, start: int) -> int:
        """查找与 `start` 处 `[` 匹配的 `]` 下标；找不到返回 -1。"""
        depth = 0
        for idx in range(start, len(text)):
            if text[idx] == "[":
                depth += 1
            elif text[idx] == "]":
                depth -= 1
                if depth == 0:
                    return idx
        return -1

    def expand(self, template: str) -> str:
        """展开给定模板字符串；绑定变量会保留在 `self.bound_vars` 中供后续调用复用。"""
        return self._expand_impl(template, 0)


# -------------------- 文法静态检查（Lint） --------------------

_HASH_TOKEN_RE = re.compile(r"#([^#]+)#")
_BIND_DECL_RE = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]*):")


def _check_brackets_and_hashes(option: str) -> Tuple[bool, bool, bool]:
    """检查单条模板是否存在未闭合方括号、奇数井号或空标记 `##`。"""
    bracket_depth = 0
    bad_bracket = False
    for ch in option:
        if ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth -= 1
            if bracket_depth < 0:
                bad_bracket = True
                break
    if bracket_depth != 0:
        bad_bracket = True

    bad_hash = (option.count("#") % 2 != 0) or ("##" in option)
    return bad_bracket, bad_hash, False


def lint_tracery_grammar(rules: Dict[str, List[str]]) -> List[str]:
    """静态检查 Tracery 文法表，合法文法返回空列表 `[]`。

    检查项：
    1. 规则候选列表为空；
    2. 未闭合的 `[` / `]` 或孤立/空 `#` 标记；
    3. 未定义的 `#symbol#` 引用（自动计入修饰器与文法内 `[var:...]` 绑定声明）；
    4. 直接或间接无基例自递归死循环（如 `"a": ["#a#"]`）。
    """
    issues: List[str] = []
    if not isinstance(rules, dict) or not rules:
        return ["文法规则字典为空"]

    declared_vars: Set[str] = set()
    for opts in rules.values():
        if not isinstance(opts, list):
            continue
        for opt in opts:
            if not isinstance(opt, str):
                continue
            for m in _BIND_DECL_RE.finditer(opt):
                declared_vars.add(m.group(1))

    known_symbols: Set[str] = set(rules.keys()) | declared_vars

    for key, opts in rules.items():
        if not isinstance(opts, list) or len(opts) == 0:
            issues.append(f"规则 `{key}` 的候选列表为空")
            continue

        direct_self_count = 0
        for idx, opt in enumerate(opts):
            if not isinstance(opt, str):
                issues.append(f"规则 `{key}` 第 {idx} 项不是字符串")
                continue

            bad_bracket, bad_hash, _ = _check_brackets_and_hashes(opt)
            if bad_bracket:
                issues.append(f"规则 `{key}` 第 {idx} 项存在未配对的方括号")
            if bad_hash:
                issues.append(f"规则 `{key}` 第 {idx} 项存在未配对或空的 `#` 标记")

            refs_in_opt: Set[str] = set()
            for tok in _HASH_TOKEN_RE.findall(opt):
                base = tok.split(".")[0].strip()
                if not base:
                    issues.append(f"规则 `{key}` 第 {idx} 项存在空符号引用")
                    continue
                refs_in_opt.add(base)
                if base not in known_symbols:
                    issues.append(f"规则 `{key}` 第 {idx} 项引用了未定义符号 `{base}`")

            if key in refs_in_opt:
                direct_self_count += 1

        if direct_self_count == len(opts):
            issues.append(f"规则 `{key}` 所有候选项均直接自递归，缺少终止基例")

    return issues


# -------------------- 八大中文跑团程序化开局原型 --------------------
# 注意：每个原型的 cliffhanger_prefill 必须满足：
# 1. 以【场景】开头；
# 2. 结尾停在半句中（无 。/！/？/!/?/.）；
# 3. 严禁出现 #pc_name#、玩家、同伴、队友、他、她，或主动动词代演「你」，
#    确保通过 authority.decode(prefill + "一丝微弱的荧光。", state) 且 authority.violates == False。

PROCEDURAL_ARCHETYPES: Dict[str, Dict[str, Any]] = {
    "coc7_harbor_fog": {
        "id": "coc7_harbor_fog",
        "label": "雾港古宅调查",
        "ruleset": "coc7",
        "description": "海雾笼罩的旧港口与失踪学者委托，适合冷峻写实的克苏鲁调查团。",
        "rules": {
            "pc_name": ["调查员"],
            "weather_adj_opt": ["", "", "湿冷刺骨的", "夹杂着咸腥味的", "令人窒息的"],
            "place_pool": [
                "黑锚码头旧仓库",
                "白崖灯塔看守所",
                "盐雾街七号老宅",
                "潮汐学会旧阅览室",
            ],
            "npc_pool": [
                "古籍修复师周明远",
                "退休引水员陈伯",
                "报社摄影师沈微",
                "港口验尸官陆承",
            ],
            "faction_pool": [
                "潮汐互助会",
                "海港保险行",
                "圣玛丽慈善医院旧档科",
                "雾港民俗社",
            ],
            "clue_pool": [
                "浸水黄铜怀表",
                "封蜡羊皮航海志",
                "缺页星象手稿",
                "刻着鱼鳞纹的银钥匙",
                "受潮玻璃底片",
            ],
            "sound_pool": [
                "潮水拍打朽木栈桥的闷响",
                "阁楼地板深处缓缓拖曳的摩擦声",
                "远处防波堤雾号低沉的回鸣",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "1920年代末的雾港，#pc_name#受#npc#所托，秘密核查与#faction#有关的失踪案。"
                "目前已掌握的物证包括#relic#，以及现场遗留的#clue_pool#与#clue_pool#，所有线索都指向#place#。"
            ],
            "opening_scene": [
                "入夜后，#weather_adj_opt#海雾漫过街角。你在约定的时辰抵达#place#外，"
                "门楣上油漆剥落，窗内只透出一星昏黄的煤油灯光。手头的#relic#冰凉沉手，"
                "空气里浮着旧纸与海藻腐烂的味道，隐约可闻#sound_pool#。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#半掩的木门在海风里轻晃了一寸，门缝深处缓缓浮现出",
                "【场景】你注意到#place#窗台积灰上留着一串湿漉漉的印痕，尽头正安静摆着",
                "【场景】一阵#sound_pool#过后，#place#走廊尽头的煤油灯忽然一暗，昏暗里显露出",
            ],
        },
    },
    "coc7_sanatorium_archive": {
        "id": "coc7_sanatorium_archive",
        "label": "疗养院旧档奇案",
        "ruleset": "coc7",
        "description": "停业多年的山间疗养院与异常病历档案，步步逼近的封闭空间悬疑。",
        "rules": {
            "pc_name": ["调查员"],
            "mood_adj_opt": ["", "", "发霉泛黄的", "渗着消毒水味的", "冰冷潮湿的"],
            "place_pool": [
                "松岭疗养院东翼病区",
                "灰岩精神科旧档案室",
                "山腰药房地下冷藏间",
                "旧钟楼观察病房",
            ],
            "npc_pool": [
                "前值班护士林素",
                "遗嘱律师何景行",
                "守院老人赵叔",
                "神经科助教许砚",
            ],
            "faction_pool": [
                "松岭医学基金会",
                "北区教会救济院",
                "旧市政卫生署",
                "睡眠研究小组",
            ],
            "clue_pool": [
                "涂改过的住院病历",
                "铜制病房门牌",
                "残缺蜡筒录音",
                "褪色药物配方单",
                "炭笔梦境速写本",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "#pc_name#跟随#npc#留下的地址来到已关闭多年的#place#，追查#faction#封存的异常病例。"
                "档案袋中除#relic#外，还夹着#clue_pool#与#clue_pool#，字里行间反复提及子夜敲击声。"
            ],
            "opening_scene": [
                "山雨敲打着锈迹斑斑的铁艺窗栅。#place#长廊里弥漫着#mood_adj_opt#旧纸气味，"
                "墙上挂钟停在十一点四十分。手电光束扫过斑驳瓷砖，桌上那份#relic#像是刚被人翻动过。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#深处的铁皮档案柜忽然发出一声轻微的金属弹响，敞开的抽屉边缘探出",
                "【场景】你听到#place#地下通道传来三声极具节律的叩击，紧接着昏暗的楼梯转角映出",
                "【场景】墙角的应急油灯火苗猛地压低，#place#斑驳的墙皮上隐约透出",
            ],
        },
    },
    "dnd5e_frontier_ruin": {
        "id": "dnd5e_frontier_ruin",
        "label": "边境遗迹委托",
        "ruleset": "dnd5e",
        "description": "边陲要塞与失落矮人哨所的经典冒险开局，兼顾探索、阵营与危机。",
        "rules": {
            "pc_name": ["冒险者"],
            "ruin_adj_opt": ["", "", "布满青苔的", "被风雪侵蚀的", "刻满古符文的"],
            "place_pool": [
                "铁砧谷旧哨塔",
                "霜脊矮人矿道入口",
                "断矛渡口石桥遗址",
                "灰橡林地古祭坛",
            ],
            "npc_pool": [
                "商队领队巴林",
                "边防斥候艾琳",
                "铁匠铺掌柜托尔",
                "流浪吟游诗人卢卡",
            ],
            "faction_pool": [
                "银盾冒险者公会",
                "北境铁匠行会",
                "灰袍学者团",
                "翡翠巡林客",
            ],
            "clue_pool": [
                "黯淡的秘银徽章",
                "残破皮质地城图",
                "微温的火绒符石",
                "矮人封泥信筒",
                "刻字青铜罗盘",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "在北境边陲，#pc_name#接受#faction#与#npc#的共同委托，前往传闻异动的#place#查明商队失联真相。"
                "临行前获得的#relic#，以及随身携带的#clue_pool#与#clue_pool#，将在遗迹深处派上用场。"
            ],
            "opening_scene": [
                "暮色沉入山脊，#ruin_adj_opt#石门在松林尽头显露轮廓。#place#前散落着折断的箭矢与熄灭不久的篝火余烬，"
                "行囊里的#relic#微微发烫，石阶深处吹出一股带着铁锈与冷雾的风。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#石门缝隙中吹来一阵带着松脂与铁锈味的冷风，黑暗石阶下方缓缓亮起",
                "【场景】你注意到#place#残破的符文立柱突然泛起微光，石缝间悄然滑落出",
                "【场景】篝火余烬被突如其来的山风卷起，#place#半塌的拱门阴影后浮现出",
            ],
        },
    },
    "dnd5e_sunken_citadel": {
        "id": "dnd5e_sunken_citadel",
        "label": "沉没圣殿寻秘",
        "ruleset": "dnd5e",
        "description": "雾沼深处的古老圣殿与星象机关，充满奇幻色彩与古老谜题。",
        "rules": {
            "pc_name": ["冒险者"],
            "mist_adj_opt": ["", "", "泛着磷光的", "低垂浓密的", "微凉潮湿的"],
            "place_pool": [
                "沉月沼泽尖塔",
                "镜湖水下回廊",
                "翡翠藤蔓圣殿中庭",
                "旧星象台断桥",
            ],
            "npc_pool": [
                "草药师梅拉",
                "沼泽摆渡人奥伦",
                "星象学徒赛琳",
                "老猎手格雷",
            ],
            "faction_pool": [
                "星穹观象会",
                "自由城邦遗物局",
                "苍翠德鲁伊环",
                "黎明圣堂",
            ],
            "clue_pool": [
                "裂纹星盘碎片",
                "银叶护符",
                "防水油布咒文卷",
                "月光石英棱镜",
                "古精灵印戒",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "#pc_name#沿着#npc#标记的湿地水道深入禁区，为#faction#寻找传说中的#place#核心密室。"
                "随身线索除#relic#外，还有途中收集的#clue_pool#与#clue_pool#。"
            ],
            "opening_scene": [
                "浅水没过石阶，#mist_adj_opt#泽雾在残柱间缓缓流动。#place#中央的石台半浸在清冷的积水中，"
                "水面映出扭曲的星影，怀里的#relic#仿佛与石碑产生了微弱共鸣。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#积水表面无风起涟漪，石台基座的古老沟槽里缓缓浮出",
                "【场景】你听到#place#穹顶垂落的藤蔓间传来清脆的石片碰撞声，紧接着水雾中显露出",
                "【场景】石碑表面的水渍沿刻痕迅速退去，#place#中央祭坛下方透出",
            ],
        },
    },
    "cpred_neon_extraction": {
        "id": "cpred_neon_extraction",
        "label": "霓虹黑箱截获",
        "ruleset": "cpred",
        "description": "酸雨霓虹下的下层区交接任务，企业叛逃者、加密芯片与暗流涌动。",
        "rules": {
            "pc_name": ["边际行者"],
            "neon_adj_opt": ["", "", "滋滋闪烁的", "泛着洋红色光晕的", "雨水模糊的"],
            "place_pool": [
                "旧船坞九号集装箱区",
                "下层区蓝月面馆后巷",
                "废弃磁悬浮维修站",
                "黑市义体诊所顶楼",
            ],
            "npc_pool": [
                "中间人老K",
                "义体医生薇拉",
                "前安保技术员阿哲",
                "黑客线人雪莉",
            ],
            "faction_pool": [
                "泽塔生物安保部",
                "铁锈帮",
                "灰鲸物流集团",
                "霓虹网行者互助社",
            ],
            "clue_pool": [
                "军用级加密分离芯片",
                "一次性加密脉冲终端",
                "染血企业通行卡",
                "拆封的神经阻断剂盒",
                "手写频率纸条",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "2049年的酸雨之夜，#pc_name#接下#npc#派发的紧急单子：在#faction#反应过来前，"
                "于#place#完成目标黑箱交接。目前手头只有#relic#，以及随身准备的#clue_pool#与#clue_pool#。"
            ],
            "opening_scene": [
                "高架桥下的全息广告投下#neon_adj_opt#冷光，雨水顺着锈蚀管道滴进积水洼。"
                "#place#铁卷门半拉着，空调外机轰鸣掩盖了远处警笛声，终端屏幕上的#relic#校验进度条停在九成。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#头顶的霓虹灯管骤然频闪两次，湿漉漉的卷帘门缝隙外缓缓滑进",
                "【场景】你注意到#place#角落那台离线终端的指示灯突然由红转绿，屏幕上跳出一行短讯，紧接着门外传来",
                "【场景】酸雨敲打铁皮棚顶的节奏猛地一乱，#place#昏暗的货架通道深处闪过",
            ],
        },
    },
    "cpred_orbital_broker": {
        "id": "cpred_orbital_broker",
        "label": "轨道中介暗约",
        "ruleset": "cpred",
        "description": "旧货港酒吧里的秘密竞价与失控原型义体，高张力赛博黑色叙事。",
        "rules": {
            "pc_name": ["边际行者"],
            "bar_adj_opt": ["", "", "烟雾缭绕的", "低音炮震颤的", "油渍斑驳的"],
            "place_pool": [
                "锈港低轨酒吧包厢",
                "旧冷却塔观景廊",
                "自动化货柜中转站",
                "地下信号塔机房",
            ],
            "npc_pool": [
                "情报贩子马库斯",
                "改装技师小棠",
                "走私船长雷诺",
                "前公司审计官林岚",
            ],
            "faction_pool": [
                "轨道货运联盟",
                "赤铜改装社",
                "苍白信号网络",
                "港区私人安保",
            ],
            "clue_pool": [
                "无编号原型义体核心",
                "离线冷钱包私钥牌",
                "加密航运舱单",
                "受损光学义眼模块",
                "高频干扰器外壳",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "#pc_name#应#npc#暗约前往#place#，围绕一件牵动#faction#神经的失窃货物展开谈判。"
                "桌面上摆着作为凭证的#relic#，暗袋里则藏着#clue_pool#与#clue_pool#以备不测。"
            ],
            "opening_scene": [
                "#bar_adj_opt#灯光切开浑浊空气，#place#通风口持续吐出带着机油味的热风。"
                "合成酒杯在金属桌上凝出水珠，那枚#relic#的散热口发出几乎不可闻的高频嗡鸣。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#隔间的电磁锁突然发出短促的断电轻响，半透明磨砂玻璃外映出",
                "【场景】你察觉到#place#内的局部无线频段瞬间陷入静默，桌上的#relic#外壳裂开一道细缝，透出",
                "【场景】低沉的通风机声戛然而止，#place#昏红的应急灯亮起，吧台拐角处缓缓推来",
            ],
        },
    },
    "freeform_clockwork_express": {
        "id": "freeform_clockwork_express",
        "label": "发条特快谜局",
        "ruleset": "freeform",
        "description": "暴雪夜停靠在荒原上的蒸汽长途列车，失窃密封函与各怀鬼胎的乘客。",
        "rules": {
            "pc_name": ["旅人"],
            "snow_adj_opt": ["", "", "呼啸卷地的", "细密冰冷的", "遮天蔽日的"],
            "place_pool": [
                "银松号特快三号餐车",
                "发条列车尾部观景车厢",
                "霜岭临时加水站候车棚",
                "列车行李车厢隔间",
            ],
            "npc_pool": [
                "老列车长温特",
                "钟表匠学徒苏瑾",
                "外交信使莫里斯",
                "植物学家白露",
            ],
            "faction_pool": [
                "跨大陆铁路公司",
                "皇家邮政密函局",
                "时钟行会",
                "极光商会",
            ],
            "clue_pool": [
                "火漆微裂的密封信封",
                "停摆的黄铜怀表",
                "涂抹煤灰的车票存根",
                "银质行李牌",
                "折角时刻表",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "风雪封山的夜晚，#pc_name#乘坐由#faction#运营的长途列车被迫停靠，并卷入#npc#报案的密封物失窃事件。"
                "目前线索集中在#place#，除#relic#之外，现场还发现了#clue_pool#与#clue_pool#。"
            ],
            "opening_scene": [
                "车窗外是#snow_adj_opt#暴雪，蒸汽管道在车厢底部发出有节奏的嘶鸣。"
                "#place#的黄铜壁灯微微摇晃，红绒桌布上还留着半杯温热的红茶，与#relic#并排摆在木托盘边。"
            ],
            "cliffhanger_prefill": [
                "【场景】列车车身猛地轻颤了一下，#place#连接处的滑门自行错开半掌，冷风里飘进",
                "【场景】你注意到#place#车窗结霜的玻璃外闪过一束提灯光影，紧接着脚边滚来",
                "【场景】蒸汽阀门泄压的白雾掠过走廊，#place#昏黄的壁灯光晕中显露出",
            ],
        },
    },
    "freeform_starlight_outpost": {
        "id": "freeform_starlight_outpost",
        "label": "星际前哨失联",
        "ruleset": "freeform",
        "description": "深空边缘监听站的异常唤醒与未知窄频信号，适合科幻悬疑自由团。",
        "rules": {
            "pc_name": ["值守员"],
            "space_adj_opt": ["", "", "冰冷死寂的", "微弱震颤的", "泛着琥珀警示光的"],
            "place_pool": [
                "极星七号监听站主控舱",
                "深空灯塔休眠舱走廊",
                "轨道温室水培区",
                "外环气闸检修间",
            ],
            "npc_pool": [
                "导航官陈曦",
                "轮机师卡尔",
                "生态员林语",
                "通讯专家诺亚",
            ],
            "faction_pool": [
                "深空航标局",
                "远星科考署",
                "自由采矿联合体",
                "零重力维修团",
            ],
            "clue_pool": [
                "未归档黑匣子磁带",
                "手写气闸日志板",
                "低电量个人信标",
                "异常频谱打印纸",
                "失压样本密封管",
            ],
            "pinned_context": [
                "[place:#place_pool#][npc:#npc_pool#][faction:#faction_pool#][relic:#clue_pool#]"
                "在远离航道的深空前哨，#pc_name#提前脱离休眠，协助#npc#排查#faction#监听站与外界失联的原因。"
                "核心异常出现在#place#，目前已收回#relic#，以及现场遗留的#clue_pool#与#clue_pool#。"
            ],
            "opening_scene": [
                "循环风机的低鸣充斥着#space_adj_opt#舱室。#place#的观察窗外悬着缓慢旋转的冰环小行星，"
                "主控台边缘的#relic#仍在以每三秒一次的频率闪烁微弱蓝光。"
            ],
            "cliffhanger_prefill": [
                "【场景】#place#的气压平衡阀突然发出短促的泄气声，观测窗反光里缓缓浮现出",
                "【场景】你听到#place#外壳传来一声低沉的金属共振，紧接着主控台日志屏自动滚出一行坐标与",
                "【场景】琥珀色休眠警示灯骤然切换为常亮，#place#气闸内侧的雾气散开，露出",
            ],
        },
    },
}


# -------------------- 公开查询与种子生成入口 --------------------


def _canonical_ruleset(ruleset: str) -> str:
    """将规则集别名归一化（cpred2049 映射到 cpred）。"""
    rs = (ruleset or "").strip().lower()
    if rs == "cpred2049":
        return "cpred"
    return rs


def list_procedural_archetypes(ruleset: str = "") -> List[Dict[str, Any]]:
    """列出可用的程序化开局原型元数据；传空字符串返回全部。"""
    target = _canonical_ruleset(ruleset)
    items: List[Dict[str, Any]] = []
    for arch in PROCEDURAL_ARCHETYPES.values():
        if target and arch["ruleset"] != target:
            continue
        items.append(
            {
                "id": arch["id"],
                "label": arch["label"],
                "ruleset": arch["ruleset"],
                "description": arch["description"],
            }
        )
    return items


def generate_procedural_seed(
    ruleset: str,
    *,
    archetype_id: str = "",
    pc_name: str = "调查员",
    seed: Optional[int] = None,
) -> ProceduralSeedResult:
    """基于规则集或指定原型生成一套跨段实体一致的程序化开局种子。"""
    seed_used = int(seed) if seed is not None else random.SystemRandom().randint(1, 999999)
    canonical_rs = _canonical_ruleset(ruleset) or "freeform"

    if archetype_id:
        if archetype_id not in PROCEDURAL_ARCHETYPES:
            raise ValueError(f"未知的程序化开局原型：{archetype_id}")
        arch = PROCEDURAL_ARCHETYPES[archetype_id]
    else:
        candidates = [
            a for a in PROCEDURAL_ARCHETYPES.values() if a["ruleset"] == canonical_rs
        ]
        if not candidates:
            candidates = [
                a for a in PROCEDURAL_ARCHETYPES.values() if a["ruleset"] == "freeform"
            ] or list(PROCEDURAL_ARCHETYPES.values())
        picker = random.Random(seed_used)
        arch = picker.choice(candidates)

    engine = TraceryEngine(arch["rules"], seed=seed_used)
    clean_pc = (pc_name or "").strip() or "调查员"
    engine.bound_vars["pc_name"] = clean_pc

    pinned_context = engine.expand("#pinned_context#").strip()
    opening_scene = engine.expand("#opening_scene#").strip()
    cliffhanger_prefill = (
        engine.expand("#cliffhanger_prefill#").strip().rstrip("。！？!?.…")
    )

    return ProceduralSeedResult(
        archetype_id=arch["id"],
        archetype_label=arch["label"],
        ruleset=arch["ruleset"],
        seed_used=seed_used,
        pinned_context=pinned_context,
        opening_scene=opening_scene,
        cliffhanger_prefill=cliffhanger_prefill,
        bound_vars=dict(engine.bound_vars),
    )
