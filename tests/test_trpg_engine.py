"""TRPG 新引擎专项测试：规则集、流式标记扣留、play() 事件流、检定、撤销、摘要折叠、模组与向后兼容。

全部测试不依赖 API Key 或外网。
"""

import json
import py_compile
import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(".").resolve() / "src"))

from trpg import (
    CharacterCard,
    CharacterSheet,
    ChatMessage,
    CheckRequest,
    DMAgent,
    FakeLLMClient,
    Persona,
    Resource,
    SessionState,
    SheetChange,
    StreamMarkerFilter,
    TRPGSession,
    TRPGStore,
    eval_value_expr,
    get_ruleset,
    list_modules,
    list_rulesets,
    load_module,
    max_value_expr,
    roll,
    roll_d100_bonus_penalty,
    roll_keep_highest,
    roll_keep_lowest,
    split_dm_output,
)
from trpg.character_agent import CharacterAgent
from trpg.prompts import STATE_MARKER, build_dm_messages
from writing_assistant import DeepSeekClient, LLMError, WorldWikiAgent


# -------------------- 固定随机源辅助 --------------------
class _FixedRNG:
    """按预设序列返回 randint 值的确定性随机源。"""

    def __init__(self, values):
        self._values = list(values)
        self._idx = 0

    def randint(self, a, b):
        if self._idx < len(self._values):
            v = self._values[self._idx]
            self._idx += 1
            return max(a, min(b, v))
        return a

    def random(self):
        return 0.0

    def choice(self, seq):
        return seq[0]

    def shuffle(self, seq):
        return None


# -------------------- 骰子工具测试 --------------------
def test_dice_helpers():
    rng = random.Random(42)
    t, d = roll("2d6+1", rng=rng)
    assert 3 <= t <= 13 and "2d6" in d

    total_h, all_h, kept_h = roll_keep_highest(4, 6, keep=3, rng=_FixedRNG([2, 6, 1, 5]))
    assert total_h == 13 and all_h == [2, 6, 1, 5] and kept_h == [6, 5, 2]

    total_l, all_l, kept_l = roll_keep_lowest(2, 20, keep=1, rng=_FixedRNG([17, 4]))
    assert total_l == 4 and kept_l == [4]

    # CoC 奖励骰：00+0=100 应劣于 10+0=10
    chosen_b, cands_b, detail_b = roll_d100_bonus_penalty(bonus=1, rng=_FixedRNG([0, 0, 1]))
    assert cands_b == [100, 10] and chosen_b == 10 and "奖励骰" in detail_b

    # CoC 惩罚骰：取最大值
    chosen_p, cands_p, detail_p = roll_d100_bonus_penalty(penalty=1, rng=_FixedRNG([5, 2, 8]))
    assert cands_p == [25, 85] and chosen_p == 85 and "惩罚骰" in detail_p

    # 表达式求值
    assert eval_value_expr("-3")[0] == -3
    assert eval_value_expr("+5")[0] == 5
    v, _ = eval_value_expr("-1d6", rng=_FixedRNG([4]))
    assert v == -4
    assert max_value_expr("1d6") == 6
    assert max_value_expr("1d4+2") == 6
    print("✅ 骰子辅助函数测试通过")


# -------------------- 规则集注册表 --------------------
def test_ruleset_registry():
    items = list_rulesets()
    ids = {r["id"] for r in items}
    assert {"coc7", "dnd5e", "freeform"} <= ids
    for r in items:
        assert r["name"] and r["gm_title"] and "description" in r
    assert get_ruleset("coc7").gm_title == "KP"
    assert get_ruleset("dnd5e").gm_title == "DM"
    assert get_ruleset("freeform").gm_title == "主持人"
    assert get_ruleset("nonexistent").id == "freeform"
    print("✅ 规则集注册表测试通过")


# -------------------- CoC 7e 规则集 --------------------
def test_coc7_random_sheet_formulas():
    rs = get_ruleset("coc7")
    sheet = rs.random_sheet("测试调查员", rng=random.Random(7))
    assert sheet.ruleset == "coc7"
    assert set(["STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU"]) <= set(sheet.attributes)
    assert sheet.resources["HP"].max == max(1, (sheet.attributes["CON"] + sheet.attributes["SIZ"]) // 10)
    assert sheet.resources["MP"].max == max(1, sheet.attributes["POW"] // 5)
    assert sheet.resources["SAN"].current == min(99, sheet.attributes["POW"])
    assert 15 <= sheet.resources["LUCK"].current <= 90
    assert "侦查" in sheet.skills and "图书馆使用" in sheet.skills
    print("✅ CoC7 随机建卡公式测试通过")


def test_coc7_critical_fumble_and_difficulty():
    rs = get_ruleset("coc7")
    sheet = rs.default_sheet("周明远")
    sheet.skills["侦查"] = 60  # regular 60 / hard 30 / extreme 12

    # 1 -> critical
    res_crit = rs.resolve(CheckRequest(actor="周明远", kind="skill", target="侦查"), sheet, rng=_FixedRNG([1, 0]))
    assert res_crit.outcome == "critical" and res_crit.success is True and res_crit.total == 1

    # 100 -> fumble (units=0, tens=0 -> 100)
    res_fumb = rs.resolve(CheckRequest(actor="周明远", kind="skill", target="侦查"), sheet, rng=_FixedRNG([0, 0]))
    assert res_fumb.outcome == "fumble" and res_fumb.success is False and res_fumb.total == 100

    # 目标 <50 时 96 也是大失败
    sheet.skills["锁匠"] = 40
    res_fumb_low = rs.resolve(CheckRequest(actor="周明远", kind="skill", target="锁匠"), sheet, rng=_FixedRNG([6, 9]))
    assert res_fumb_low.total == 96 and res_fumb_low.outcome == "fumble"

    # 目标 >=50 时 96 只是普通失败
    res_fail_high = rs.resolve(CheckRequest(actor="周明远", kind="skill", target="侦查"), sheet, rng=_FixedRNG([6, 9]))
    assert res_fail_high.total == 96 and res_fail_high.outcome == "failure"

    # 困难难度：rolled=45（<=60 但 >30）→ 失败
    res_hard_fail = rs.resolve(
        CheckRequest(actor="周明远", kind="skill", target="侦查", difficulty="hard"),
        sheet,
        rng=_FixedRNG([5, 4]),
    )
    assert res_hard_fail.total == 45 and res_hard_fail.target_value == 30 and res_hard_fail.success is False

    # 极难成功：rolled=10（<=12）
    res_ext = rs.resolve(
        CheckRequest(actor="周明远", kind="skill", target="侦查", difficulty="extreme"),
        sheet,
        rng=_FixedRNG([0, 1]),
    )
    assert res_ext.total == 10 and res_ext.outcome == "extreme" and res_ext.success is True

    # 奖励骰：units=5, tens=[8, 2] -> 取 25
    res_bonus = rs.resolve(
        CheckRequest(actor="周明远", kind="skill", target="侦查", advantage="bonus"),
        sheet,
        rng=_FixedRNG([5, 8, 2]),
    )
    assert res_bonus.total == 25 and res_bonus.success is True
    print("✅ CoC7 大成功/大失败/难度/奖励骰测试通过")


def test_coc7_sanity_and_clamps():
    rs = get_ruleset("coc7")
    sheet = rs.default_sheet("周明远")
    sheet.resources["SAN"] = Resource(current=50, max=99)

    # 失败掷出 70 -> 损失 1d6，掷出 5 -> 触发临时疯狂提示
    res = rs.resolve(
        CheckRequest(actor="周明远", kind="sanity", dice="1/1d6"),
        sheet,
        rng=_FixedRNG([0, 7, 5]),
    )
    assert res.success is False and sheet.resources["SAN"].current == 45
    assert any("临时疯狂" in a for a in res.applied)

    # 理智大失败 -> 取最大损失 6
    res_f = rs.resolve(
        CheckRequest(actor="周明远", kind="sanity", dice="1/1d6"),
        sheet,
        rng=_FixedRNG([0, 0]),
    )
    assert res_f.outcome == "fumble" and sheet.resources["SAN"].current == 39

    # SAN 归零 -> 永久疯狂 & clamp
    msg_san = rs.apply_change(sheet, SheetChange(actor="周明远", stat="SAN", op="add", value="-999"))
    assert sheet.resources["SAN"].current == 0
    assert "永久疯狂" in sheet.conditions and "永久疯狂" in msg_san

    # HP 归零 -> 濒死 & clamp；超 max 也 clamp
    msg_hp = rs.apply_change(sheet, SheetChange(actor="周明远", stat="HP", op="add", value="-999"))
    assert sheet.resources["HP"].current == 0
    assert "濒死" in sheet.conditions and "濒死" in msg_hp

    rs.apply_change(sheet, SheetChange(actor="周明远", stat="HP", op="add", value="999"))
    assert sheet.resources["HP"].current == sheet.resources["HP"].max
    print("✅ CoC7 理智检定/疯狂提示/数值 clamp 测试通过")


def test_coc7_luck_and_damage():
    rs = get_ruleset("coc7")
    sheet = rs.default_sheet("周明远")
    sheet.resources["LUCK"] = Resource(current=60, max=99)
    res_luck = rs.resolve(CheckRequest(actor="周明远", kind="luck"), sheet, rng=_FixedRNG([0, 4]))
    assert res_luck.total == 40 and res_luck.success is True
    res_dmg = rs.resolve(CheckRequest(actor="周明远", kind="damage", dice="1d6", modifier=2), sheet, rng=_FixedRNG([3]))
    assert res_dmg.total == 5 and res_dmg.success is True
    print("✅ CoC7 幸运与伤害掷骰测试通过")


# -------------------- D&D 5e-lite 规则集 --------------------
def test_dnd5e_sheet_and_checks():
    rs = get_ruleset("dnd5e")
    sheet = rs.random_sheet("陆星河", rng=random.Random(11))
    assert sheet.ruleset == "dnd5e"
    assert all(3 <= v <= 18 for v in sheet.attributes.values())
    assert "AC" in sheet.derived and "先攻" in sheet.derived and "熟练加值" in sheet.derived

    sheet.attributes["DEX"] = 16  # +3
    sheet.skills["察觉"] = 4
    # 优势：2d20 [5, 16] 取 16 + 4 = 20 vs DC 15 -> 成功
    res_adv = rs.resolve(
        CheckRequest(actor="陆星河", kind="skill", target="察觉", dc=15, advantage="advantage"),
        sheet,
        rng=_FixedRNG([5, 16]),
    )
    assert res_adv.total == 20 and res_adv.success is True and res_adv.rolls == [5, 16]

    # 劣势：2d20 [18, 3] 取 3 + 4 = 7 vs DC 15 -> 失败
    res_dis = rs.resolve(
        CheckRequest(actor="陆星河", kind="skill", target="察觉", dc=15, advantage="disadvantage"),
        sheet,
        rng=_FixedRNG([18, 3]),
    )
    assert res_dis.total == 7 and res_dis.success is False

    # 自然 20 大成功（即使 DC 99）
    res_nat20 = rs.resolve(
        CheckRequest(actor="陆星河", kind="attack", target="DEX", dc=99),
        sheet,
        rng=_FixedRNG([20]),
    )
    assert res_nat20.outcome == "critical" and res_nat20.success is True

    # 自然 1 大失败（即使 DC 1）
    res_nat1 = rs.resolve(
        CheckRequest(actor="陆星河", kind="save", target="CON", dc=1),
        sheet,
        rng=_FixedRNG([1]),
    )
    assert res_nat1.outcome == "fumble" and res_nat1.success is False

    # 伤害骰
    res_dmg = rs.resolve(CheckRequest(actor="陆星河", kind="damage", dice="2d6", modifier=3), sheet, rng=_FixedRNG([2, 5]))
    assert res_dmg.total == 10

    # HP 归零 -> 昏迷
    msg = rs.apply_change(sheet, SheetChange(actor="陆星河", stat="HP", op="add", value="-999"))
    assert sheet.resources["HP"].current == 0 and "昏迷" in sheet.conditions and "昏迷" in msg
    print("✅ D&D5e 建卡/优劣势/自然20/自然1/伤害/昏迷测试通过")


def test_dnd5e_and_coc_conditions_inventory_changes():
    rs = get_ruleset("dnd5e")
    sheet = rs.default_sheet("艾琳")
    rs.apply_change(sheet, SheetChange(actor="艾琳", stat="inventory", op="add", value="银钥匙"))
    assert "银钥匙" in sheet.inventory
    rs.apply_change(sheet, SheetChange(actor="艾琳", stat="inventory", op="add", value="-银钥匙"))
    assert "银钥匙" not in sheet.inventory
    rs.apply_change(sheet, SheetChange(actor="艾琳", stat="conditions", op="add", value="中毒"))
    assert "中毒" in sheet.conditions
    rs.apply_change(sheet, SheetChange(actor="艾琳", stat="conditions", op="add", value="-中毒"))
    assert "中毒" not in sheet.conditions
    print("✅ 物品与状态变更测试通过")


# -------------------- Freeform 规则集 --------------------
def test_freeform_ruleset():
    rs = get_ruleset("freeform")
    res_ok = rs.resolve(CheckRequest(actor="旅人", target="跳跃", modifier=2), None, rng=_FixedRNG([10]))
    assert res_ok.total == 12 and res_ok.target_value == 12 and res_ok.success is True
    res_fail = rs.resolve(CheckRequest(actor="旅人", target="跳跃"), None, rng=_FixedRNG([11]))
    assert res_fail.success is False
    res_crit = rs.resolve(CheckRequest(actor="旅人", target="跳跃", dc=30), None, rng=_FixedRNG([20]))
    assert res_crit.outcome == "critical" and res_crit.success is True
    res_fumb = rs.resolve(CheckRequest(actor="旅人", target="跳跃", dc=1), None, rng=_FixedRNG([1]))
    assert res_fumb.outcome == "fumble" and res_fumb.success is False
    print("✅ Freeform 规则集测试通过")


# -------------------- <<<STATE>>> 解析与流式扣留 --------------------
def test_split_dm_output_variants():
    # 标准格式
    raw = '夜色降临。\n<<<STATE>>>\n{"state_changes":[],"suggested_actions":["前进"]}'
    nar, data = split_dm_output(raw)
    assert nar == "夜色降临。" and data["suggested_actions"] == ["前进"]

    # 带 markdown 代码块
    raw_fence = '灯火微弱。\n<<<STATE>>>\n```json\n{"wiki_notes":"线索A"}\n```'
    nar2, data2 = split_dm_output(raw_fence)
    assert nar2 == "灯火微弱。" and data2["wiki_notes"] == "线索A"

    # 无标记回退
    nar3, data3 = split_dm_output("一段没有标记的纯旁白。")
    assert nar3 == "一段没有标记的纯旁白。" and data3 == {}

    # 坏 JSON 回退（旁白不含损坏 JSON）
    nar4, data4 = split_dm_output("旁白正文。\n<<<STATE>>>\n{bad json")
    assert nar4 == "旁白正文。" and data4 == {}
    assert "bad json" not in nar4

    # 非 dict JSON 回退
    nar5, data5 = split_dm_output("旁白。\n<<<STATE>>>\n[1,2,3]")
    assert nar5 == "旁白。" and data5 == {}
    print("✅ split_dm_output 各类容错测试通过")


def test_stream_marker_holdback_char_by_char():
    full = '这是旁白内容<不是标记>继续。\n<<<STATE>>>\n{"secret_json":true,"state_changes":[]}'
    flt = StreamMarkerFilter()
    emitted = []
    for ch in full:
        out = flt.feed(ch)
        if out:
            emitted.append(out)
    tail, raw = flt.finish()
    if tail:
        emitted.append(tail)
    joined = "".join(emitted)
    assert raw == full
    assert "<<<STATE>>>" not in joined
    assert "secret_json" not in joined
    assert "<<<" not in joined
    assert "这是旁白内容<不是标记>继续。" in joined
    print("✅ StreamMarkerFilter 逐字符扣留测试通过")


def test_stream_marker_holdback_partial_prefix_without_marker():
    full = "只有旁白没有标记，末尾有 <<<"
    flt = StreamMarkerFilter()
    out = flt.feed(full)
    tail, _ = flt.finish()
    assert out + tail == full
    print("✅ StreamMarkerFilter 无标记尾部刷新测试通过")


def test_dm_agent_narrate_and_stream():
    fake = FakeLLMClient(check_every=10, chunk_size=3)
    state = SessionState(
        title="灯塔",
        ruleset="coc7",
        scenario="海岸灯塔",
        persona=Persona(name="周明远", sheet=get_ruleset("coc7").default_sheet("周明远")),
    )
    dm = DMAgent(fake)
    tokens = []
    patch = None
    for kind, val in dm.narrate_stream(state):
        if kind == "token":
            tokens.append(val)
        elif kind == "patch":
            patch = val
    streamed = "".join(tokens)
    assert STATE_MARKER not in streamed and "state_changes" not in streamed
    assert patch is not None and patch.narration
    patch_non_stream = dm.narrate(state)
    assert patch_non_stream.narration
    print("✅ DMAgent 非流式与流式测试通过")


def test_dm_prompt_includes_extended_sections():
    rs = get_ruleset("coc7")
    state = SessionState(
        title="雾灯旧档",
        ruleset="coc7",
        scenario="1927 年灯塔",
        secrets="绝密真相XYZ",
        summary="此前已发现旧信件",
        summary_upto=1,
        persona=Persona(name="周明远", description="记者", sheet=rs.default_sheet("周明远")),
    )
    state.scene.location = "灯塔门厅"
    state.messages = [
        ChatMessage(name="DM", kind="dm", content="被折叠的旧消息ABC"),
        ChatMessage(name="周明远", kind="user", content="我观察门厅"),
    ]
    msgs = build_dm_messages(state)
    full = "\n".join(m["content"] for m in msgs)
    assert "克苏鲁" in full
    assert "绝密真相XYZ" in full
    assert "此前已发现旧信件" in full
    assert "灯塔门厅" in full
    assert "SAN" in full
    assert STATE_MARKER in full
    assert "被折叠的旧消息ABC" not in full, "summary_upto 之前消息不应再进 prompt"
    assert "我观察门厅" in full
    print("✅ build_dm_messages 扩展注入与摘要切片测试通过")


def test_character_agent_stream_crosstalk_cut():
    class _CrosstalkFake:
        def chat_completion_stream(self, messages, temperature=0.85):
            for ch in "我先看看四周。\n苏晚：不许抢我的台词！":
                yield ch

    state = SessionState(
        persona=Persona(name="玩家"),
        characters=[CharacterCard(name="林朔"), CharacterCard(name="苏晚")],
    )
    agent = CharacterAgent(_CrosstalkFake())
    tokens = []
    final = ""
    for kind, val in agent.act_stream(state, state.characters[0]):
        if kind == "token":
            tokens.append(val)
        else:
            final = val
    assert final == "我先看看四周。"
    assert "苏晚" not in "".join(tokens)
    print("✅ CharacterAgent 流式防串戏测试通过")


# -------------------- play() 全流程测试 --------------------
def _coc_state(auto_roll=False, secrets="秘密真相"):
    rs = get_ruleset("coc7")
    return SessionState(
        title="雾灯测试",
        ruleset="coc7",
        scenario="寒礁灯塔调查",
        secrets=secrets,
        persona=Persona(name="周明远", description="记者", sheet=rs.default_sheet("周明远")),
        characters=[CharacterCard(name="沈阿棠", description="学徒", first_mes="{{char}}提灯迎向{{user}}。", talkativeness=1.0)],
        auto_roll=auto_roll,
    )


def _collect_play(session, action):
    return list(session.play(action))


def test_play_start_with_seed_wiki_and_no_secrets_leak():
    fake = FakeLLMClient(check_every=10, chunk_size=4)
    state = _coc_state(secrets="KP_TOP_SECRET_999")
    session = TRPGSession(state, fake, wiki_agent=WorldWikiAgent(fake), rng=random.Random(1))
    events = _collect_play(session, {"type": "start", "seed_wiki": True})
    types = [e["type"] for e in events]
    assert "progress" in types
    assert "wiki_updated" in types
    assert "state" in types
    assert types[-1] == "done"
    assert state.wiki is not None and len(state.wiki.pages) >= 1
    assert any("沈阿棠提灯迎向周明远" in m.content for m in state.messages)
    # 严禁泄露 secrets / turn_snapshots / <<<STATE>>>
    state_ev = [e for e in events if e["type"] == "state"][-1]["state"]
    assert "secrets" not in state_ev
    assert "turn_snapshots" not in state_ev
    token_text = "".join(e["text"] for e in events if e["type"] == "token")
    assert STATE_MARKER not in token_text
    assert "KP_TOP_SECRET_999" not in token_text
    print("✅ play(start) 开团与敏感字段剥离测试通过")


def test_play_say_pending_check_then_roll_continue():
    fake = FakeLLMClient(check_every=1, chunk_size=5)
    state = _coc_state(auto_roll=False)
    session = TRPGSession(state, fake, rng=random.Random(2))

    # 玩家行动触发检定 → 挂起并暂停本回合
    events1 = _collect_play(session, {"type": "say", "text": "我仔细调查墙角的痕迹。"})
    types1 = [e["type"] for e in events1]
    assert "check_required" in types1
    assert state.round == 0, "挂起检定时不应递增回合"
    assert len(state.pending_checks) == 1
    assert not any(m.kind == "character" for m in state.messages), "暂停时不应触发同伴发言"
    check_id = state.pending_checks[0].id

    # 结算检定 → 清空 pending → DM 后续演绎 → 同伴发言 → 回合 +1
    events2 = _collect_play(session, {"type": "roll", "check_ids": [check_id]})
    types2 = [e["type"] for e in events2]
    assert "check_result" in types2
    assert len(state.pending_checks) == 0
    assert state.round == 1
    assert any(m.kind == "system" and "check" in m.meta for m in state.messages)
    assert any(m.kind == "character" for m in state.messages)
    # token 中绝无 <<<STATE>>>
    all_tokens = "".join(e["text"] for e in events1 + events2 if e["type"] == "token")
    assert STATE_MARKER not in all_tokens
    print("✅ play(say → check_required → roll) 挂起与继续流程测试通过")


def test_play_auto_roll_completes_round():
    fake = FakeLLMClient(check_every=1, chunk_size=5)
    state = _coc_state(auto_roll=True)
    session = TRPGSession(state, fake, rng=random.Random(3))

    events = _collect_play(session, {"type": "say", "text": "我检查木门锁具。"})
    types = [e["type"] for e in events]
    assert "check_required" not in types
    assert "check_result" in types
    assert len(state.pending_checks) == 0
    assert state.round == 1
    assert any(m.kind == "character" for m in state.messages)
    print("✅ play(auto_roll=True) 自动结算并推进回合测试通过")


def test_play_npc_check_resolves_immediately():
    class _NpcCheckLLM:
        def __init__(self):
            self.calls = 0

        def chat_completion_stream(self, messages, temperature=0.8):
            self.calls += 1
            if self.calls == 1:
                text = (
                    '地板下方有一道狭窄的缝。\n<<<STATE>>>\n'
                    '{"check_requests":[{"actor":"沈阿棠","kind":"skill","target":"侦查"}]}'
                )
            else:
                text = '沈阿棠发现了隐藏开关。\n<<<STATE>>>\n{"suggested_actions":["拉动开关"]}'
            for i in range(0, len(text), 4):
                yield text[i : i + 4]

        def chat_completion(self, messages, temperature=0.85):
            return "这里有个拉杆！"

    state = _coc_state(auto_roll=False)
    session = TRPGSession(state, _NpcCheckLLM(), rng=random.Random(4))
    events = _collect_play(session, {"type": "say", "text": "让沈阿棠去看看。"})
    assert any(e["type"] == "check_result" for e in events)
    assert not any(e["type"] == "check_required" for e in events)
    assert state.round == 1
    print("✅ NPC 检定立即结算测试通过")


def test_play_sheet_changes_applied():
    class _SheetPatchLLM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield (
                '一阵冷风吹过，石块坠落擦伤了你的手臂。\n<<<STATE>>>\n'
                '{"sheet_changes":[{"actor":"周明远","stat":"HP","op":"add","value":"-3"}],'
                '"scene":{"location":"地下石廊","mood":"危急"}}'
            )

        def chat_completion(self, messages, temperature=0.85):
            return "你没事吧！"

    state = _coc_state(auto_roll=False)
    before_hp = state.persona.sheet.resources["HP"].current
    session = TRPGSession(state, _SheetPatchLLM(), rng=random.Random(5))
    _collect_play(session, {"type": "say", "text": "我推开石门。"})
    assert state.persona.sheet.resources["HP"].current == before_hp - 3
    assert state.scene.location == "地下石廊"
    assert state.scene.mood == "危急"
    print("✅ DM sheet_changes 与 scene 补丁应用测试通过")


def test_undo_last_turn_and_snapshot_cap():
    fake = FakeLLMClient(check_every=10, chunk_size=10)
    state = _coc_state()
    session = TRPGSession(state, fake, rng=random.Random(6))

    _collect_play(session, {"type": "say", "text": "第一轮行动"})
    round_after_1 = state.round
    count_after_1 = len(state.messages)

    _collect_play(session, {"type": "say", "text": "第二轮行动"})
    assert state.round == round_after_1 + 1 and len(state.messages) > count_after_1

    ok = session.undo_last_turn()
    assert ok is True
    assert state.round == round_after_1
    assert len(state.messages) == count_after_1

    # 连续推进超过上限，验证快照封顶 <=10 且内部不嵌套 turn_snapshots
    for i in range(13):
        _collect_play(session, {"type": "say", "text": f"行动{i}"})
    assert len(state.turn_snapshots) <= TRPGSession.MAX_TURN_SNAPSHOTS
    for snap in state.turn_snapshots:
        assert "turn_snapshots" not in json.loads(snap["state_json"])
    print("✅ undo_last_turn 与快照封顶测试通过")


def test_summary_folding_over_threshold():
    fake = FakeLLMClient(check_every=10, chunk_size=20)
    state = _coc_state()
    # 预先塞入超过 6000 字的历史消息
    for i in range(10):
        state.messages.append(ChatMessage(name="DM", kind="dm", content=f"第{i}段：" + "雾气弥漫。" * 200))
    session = TRPGSession(state, fake, rng=random.Random(8))
    folded = session._maybe_fold_summary()
    assert folded is True
    assert state.summary.strip() != ""
    assert state.summary_upto == 10 - TRPGSession.SUMMARY_KEEP_RECENT
    assert "summary" in fake.calls
    print("✅ 滚动剧情摘要折叠（>6000字）测试通过")


def test_dead_character_skip():
    fake = FakeLLMClient(check_every=10)
    state = SessionState(
        title="死亡测试",
        persona=Persona(name="玩家"),
        characters=[
            CharacterCard(name="甲", talkativeness=1.0),
            CharacterCard(name="乙", talkativeness=1.0, sheet=CharacterSheet(name="乙", conditions=["死亡"])),
            CharacterCard(name="丙", talkativeness=1.0),
        ],
        variables={"status": {"甲": "已死亡"}},
        speaker_strategy="list",
    )
    session = TRPGSession(state, fake, rng=random.Random(9))
    speakers = [c.name for c in session._schedule()]
    assert speakers == ["丙"], f"死亡角色应被跳过，实际：{speakers}"

    # manual speak 也应拒绝死亡角色
    events = _collect_play(session, {"type": "speak", "character": "乙"})
    assert any(e["type"] == "error" for e in events)
    print("✅ 死亡角色跳过测试通过")


def test_play_continue_regenerate_and_speak():
    fake = FakeLLMClient(check_every=10, chunk_size=6)
    state = _coc_state()
    session = TRPGSession(state, fake, rng=random.Random(10))

    ev_cont = _collect_play(session, {"type": "continue"})
    assert any(e["type"] == "message" for e in ev_cont)
    assert state.round == 1

    ev_spk = _collect_play(session, {"type": "speak", "character": "沈阿棠"})
    assert any(e["type"] == "message" and e["message"]["name"] == "沈阿棠" for e in ev_spk)
    count_before = len(state.messages)

    ev_regen = _collect_play(session, {"type": "regenerate"})
    assert len(state.messages) == count_before
    assert any(e["type"] == "message" for e in ev_regen)
    print("✅ play(continue/speak/regenerate) 测试通过")


# -------------------- 模组与向后兼容测试 --------------------
def test_modules_loading_and_secrets_redaction():
    mods = list_modules()
    assert len(mods) >= 2, f"至少应有 2 个原创模组，实际：{len(mods)}"
    rulesets = {m["ruleset"] for m in mods}
    assert "coc7" in rulesets and "dnd5e" in rulesets
    for m in mods:
        assert "secrets" not in m, "模组摘要严禁含 secrets"

    for m in mods:
        full = load_module(m["id"])
        assert full is not None
        assert full.scenario and full.secrets and full.opening_hook
        assert full.persona.sheet is not None
        if full.id in ("coc7_fog_lighthouse", "dnd5e_ember_crypt", "cpred_neon_debt"):
            assert len(full.companions) >= 1
    landing = load_module("cpred2049_101_v02")
    assert landing is not None and len(landing.companions) == 1
    assert landing.companions[0].name == "凯瑟琳·沃德"
    assert load_module("does_not_exist") is None
    print("✅ 原创模组加载与摘要脱敏测试通过")


def test_old_session_json_backward_compat():
    root = Path(tempfile.mkdtemp(prefix="trpg_compat_"))
    try:
        store = TRPGStore(root)
        sid = "s_old_legacy"
        d = store.session_dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        old_payload = {
            "session_id": sid,
            "title": "旧版存档",
            "scenario": "旧战役背景",
            "mode": "扮演",
            "persona": {"name": "老玩家", "description": "旅人"},
            "characters": [{"name": "老同伴", "description": "向导"}],
            "muted": [],
            "speaker_strategy": "natural",
            "variables": {"gold": 10},
            "round": 3,
            "wiki_maintain_interval": 5,
            "pending_wiki_notes": [],
        }
        (d / "session.json").write_text(json.dumps(old_payload, ensure_ascii=False), encoding="utf-8")
        (d / "messages.jsonl").write_text(
            json.dumps({"name": "DM", "kind": "dm", "content": "旧消息。"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        loaded = store.load_session(sid)
        assert loaded is not None
        assert loaded.title == "旧版存档" and loaded.round == 3
        assert loaded.ruleset == "freeform"
        assert loaded.summary == "" and loaded.summary_upto == 0
        assert loaded.secrets == "" and loaded.pending_checks == []
        assert loaded.auto_roll is False and loaded.turn_snapshots == []
        assert len(loaded.messages) == 1 and loaded.messages[0].id
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ 旧版 session.json 向后兼容加载测试通过")


def test_deepseek_stream_and_error():
    client = object.__new__(DeepSeekClient)
    client.model_id = "mock-model"

    class _Delta:
        def __init__(self, content):
            self.content = content

    class _Choice:
        def __init__(self, content):
            self.delta = _Delta(content)

    class _Chunk:
        def __init__(self, content):
            self.choices = [_Choice(content)]

    class _Completions:
        def __init__(self, fail=False):
            self.fail = fail

        def create(self, **params):
            assert params.get("stream") is True
            if self.fail:
                raise RuntimeError("network down")
            return iter([_Chunk("你"), _Chunk("好"), _Chunk("")])

    class _Chat:
        def __init__(self, fail=False):
            self.completions = _Completions(fail)

    class _OpenAI:
        def __init__(self, fail=False):
            self.chat = _Chat(fail)

    client.client = _OpenAI(fail=False)
    assert "".join(client.chat_completion_stream([{"role": "user", "content": "hi"}])) == "你好"

    client.client = _OpenAI(fail=True)
    try:
        list(client.chat_completion_stream([{"role": "user", "content": "hi"}]))
        assert False, "流式失败应抛 LLMError"
    except LLMError:
        pass
    print("✅ DeepSeekClient.chat_completion_stream 与错误通道测试通过")


def test_trpg_app_compiles():
    py_compile.compile("trpg_app.py", doraise=True)
    print("✅ trpg_app.py 编译兼容性检查通过")


# -------------------- 新架构专项测试：调度 / 软门禁 / OOC修正 / 防幻觉 / 动态检索 / 可插拔 --------------------


def test_single_companion_no_forced_speech_and_cooldown():
    from trpg import DefaultCompanionScheduler, RuleBasedInputClassifier

    scheduler = DefaultCompanionScheduler()
    classifier = RuleBasedInputClassifier()
    solo_state = SessionState(
        title="单同伴测试",
        ruleset="coc7",
        speaker_strategy="natural",
        persona=Persona(name="林默"),
        characters=[CharacterCard(name="沈阿棠", talkativeness=0.0, aliases=["阿棠"])],
    )
    # 1. 同伴自己的上一条消息包含名字，不应触发“自点名”
    solo_state.messages.append(ChatMessage(name="沈阿棠", kind="character", content="沈阿棠自己叹了口气。"))
    solo_state.messages.append(ChatMessage(name="林默", kind="user", content="我独自检查桌面。"))
    assert scheduler.select_speakers(solo_state, random.Random(1)) == []

    # 2. 玩家显式点名别名 → 必发言（即使 talkativeness=0）
    solo_state.messages.append(ChatMessage(name="林默", kind="user", content="阿棠，你怎么看？"))
    picked = scheduler.select_speakers(solo_state, random.Random(1))
    assert [c.name for c in picked] == ["沈阿棠"]

    # 3. pooled 策略下仅剩 1 名同伴且未点名/低积极性 → 同样允许静默
    solo_state.speaker_strategy = "pooled"
    solo_state.messages.append(ChatMessage(name="林默", kind="user", content="继续前进。"))
    assert scheduler.select_speakers(solo_state, random.Random(1)) == []

    # 4. OOC 修正期间即使高积极性也不打岔
    solo_state.speaker_strategy = "natural"
    solo_state.characters[0].talkativeness = 1.0
    parsed_ooc = classifier.classify("/ooc 改用侦查检定", solo_state)
    assert scheduler.select_speakers(solo_state, random.Random(1), parsed_input=parsed_ooc) == []
    print("✅ 单同伴无强制兜底、防自点名与 OOC 静默测试通过")


def test_soft_gates_and_ooc_correction_directives():
    fake = FakeLLMClient(check_every=1, chunk_size=12)
    state = _coc_state(auto_roll=False)
    assert state.gate_mode == "soft", "新会话默认应为软门禁模式"
    session = TRPGSession(state, fake, rng=random.Random(303))

    # 1. 软门禁：待检定挂起时直接说新话，不报错死锁，自动发出 gate_notice 并放行
    ev1 = _collect_play(session, {"type": "say", "text": "我调查地窖暗门。"})
    assert any(e["type"] == "check_required" for e in ev1)
    assert state.phase == "awaiting_roll"

    ev2 = _collect_play(session, {"type": "say", "text": "算了，我转身离开地窖。"})
    assert not any(e["type"] == "gate_blocked" for e in ev2)
    assert any(e["type"] == "gate_notice" and e["code"] == "pending_checks_bypassed" for e in ev2)

    # 2. dismiss_checks 随时取消待检定
    state.pending_checks = [CheckRequest(actor="周明远", kind="skill", target="侦查", difficulty="regular")]
    state.phase = "awaiting_roll"
    ev_dis = _collect_play(session, {"type": "dismiss_checks"})
    assert any(e["type"] == "gate_notice" and e["code"] == "pending_checks_dismissed" for e in ev_dis)
    assert state.pending_checks == [] and state.phase == "idle"

    # 3. 严格门禁下，OOC/自然语言修正指令依然享有最高通行权（可穿透 awaiting_roll 与 ended）
    state.gate_mode = "strict"
    state.pending_checks = [CheckRequest(actor="周明远", kind="skill", target="不存在的技能")]
    state.phase = "awaiting_roll"
    ev_corr = _collect_play(session, {"type": "say", "text": "我没有这个技能，请改用侦查重新裁定。"})
    assert not any(e["type"] == "gate_blocked" for e in ev_corr)
    assert any(e["type"] == "gate_notice" and e["code"] == "pending_checks_cancelled_by_ooc" for e in ev_corr)
    assert any(e["type"] == "message" and e["message"].get("meta", {}).get("ooc") for e in ev_corr)

    # 4. 终局严格锁定下，显式 correct 动作同样穿透并记录 correction 记忆
    state.phase = "ended"
    state.ended_reason = "误判死亡"
    ev_re = _collect_play(session, {"type": "correct", "text": "刚才算错伤害了，我没死"})
    assert not any(e["type"] == "gate_blocked" for e in ev_re)
    assert any(e["type"] == "gate_notice" and e["code"] == "session_reopened_by_ooc" for e in ev_re)
    assert state.phase != "ended"
    assert any(m.kind == "correction" for m in state.memory_entries)
    print("✅ 软门禁提醒放行、dismiss_checks 与 OOC 修正穿透测试通过")


def test_state_validator_anti_hallucination_skills():
    from trpg import DefaultStateChangeValidator, SessionPatch

    validator = DefaultStateChangeValidator()

    # 1. Cyberpunk RED：同义词纠偏 + 虚空技能拦截 + 禁止凭空新增技能键
    cp_rs = get_ruleset("cpred")
    cp_state = SessionState(
        title="校验测试",
        ruleset="cpred",
        persona=Persona(name="陈烬", sheet=cp_rs.default_sheet("陈烬")),
    )
    cp_patch = SessionPatch(
        narration="测试",
        check_requests=[
            CheckRequest(actor="陈烬", kind="skill", target="黑客入侵", dc=15),
            CheckRequest(actor="陈烬", kind="skill", target="御剑飞行量子炼丹", dc=15),
        ],
        sheet_changes=[
            SheetChange(actor="陈烬", stat="不存在的宇宙技能", op="add", value="5"),
            SheetChange(actor="陈烬", stat="HP", op="add", value="-3"),
        ],
    )
    vrep = validator.validate_patch(cp_state, cp_patch)
    assert len(vrep.valid_checks) == 1
    assert vrep.valid_checks[0].target == "电子安防", "同义词黑客入侵应纠偏为电子安防"
    assert any(i.severity == "rejected" and "御剑飞行量子炼丹" in i.message for i in vrep.issues)
    assert len(vrep.valid_sheet_changes) == 1 and vrep.valid_sheet_changes[0].stat == "HP"
    assert "不存在的宇宙技能" not in cp_state.persona.sheet.skills

    # 2. D&D5e 与 CoC7：apply_change 同样拒绝凭空创建新技能
    dnd_rs = get_ruleset("dnd5e")
    dnd_sheet = dnd_rs.default_sheet("艾琳")
    assert dnd_rs.apply_change(dnd_sheet, SheetChange(actor="艾琳", stat="虚空剑法", op="set", value="99")) == ""
    assert "虚空剑法" not in dnd_sheet.skills
    assert "技能：" in dnd_rs.sheet_summary(dnd_sheet), "D&D5e 摘要必须展示技能列表"
    assert "已训技能：" in cp_rs.sheet_summary(cp_state.persona.sheet), "CPRED 摘要必须展示已训技能"

    # 3. 完整回合验证：幻觉技能不会进入 pending_checks
    class _HallucinationLLM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield (
                '你试图感应虚空。\n<<<STATE>>>\n'
                '{"check_requests":[{"actor":"陈烬","kind":"skill","target":"御剑飞仙","dc":15}],'
                '"sheet_changes":[{"actor":"陈烬","stat":"仙术值","op":"set","value":"10"}]}'
            )

    sess = TRPGSession(cp_state, _HallucinationLLM(), rng=random.Random(404))
    evs = _collect_play(sess, {"type": "say", "text": "我尝试感应气流。"})
    # 虚空技能「御剑飞仙」绝不能进入 pending_checks；且按 DEF-004 必须自动重新裁定为合法属性检定而非静默跳过
    assert all(c.target != "御剑飞仙" for c in cp_state.pending_checks), "虚空技能检定应被拦截，绝不能进入 pending_checks"
    assert len(cp_state.pending_checks) == 1 and cp_state.pending_checks[0].kind == "attribute"
    assert "仙术值" not in cp_state.persona.sheet.skills
    assert any(e["type"] == "validation_report" and e["report"]["rejected_count"] >= 2 for e in evs)
    print("✅ 状态变更校验器防幻觉（同义词纠偏 / 虚空技能拦截 / 禁建新技能 / DEF-004 重裁定）测试通过")


def test_dynamic_wiki_and_long_term_memory_retrieval_and_inspector():
    from trpg import (
        DefaultContextManager,
        DefaultWorldStateProjector,
        KeywordDynamicWikiRetriever,
        KeywordLongTermMemoryRetriever,
        MemoryEntry,
    )
    from writing_assistant import WikiPage, WorldWiki

    wiki = WorldWiki(title="动态检索测试维基")
    wiki.upsert_page(
        WikiPage(
            title="铁锚酒吧",
            category="地点",
            infobox={"region": "海港下城"},
            content="海港下城最鱼龙混杂的旧酒馆，地下室暗藏走私密道。",
            links=["独眼老周"],
        )
    )
    wiki.upsert_page(
        WikiPage(
            title="独眼老周",
            category="角色",
            infobox={"affiliations": ["海港黑帮"]},
            content="铁锚酒吧的酒保，知晓黑市暗号与走私船时刻表。",
        )
    )
    wiki.upsert_page(
        WikiPage(
            title="远山冰原",
            category="地点",
            content="终年积雪的荒凉北方冰原，与海港无关。",
        )
    )

    rs = get_ruleset("coc7")
    state = SessionState(
        title="海港迷雾",
        ruleset="coc7",
        secrets="绝密幕后黑手_XYZ_999",
        dm_outline="第一幕秘密大纲_OUTLINE_888",
        persona=Persona(name="周明远", description="记者", sheet=rs.default_sheet("周明远")),
        wiki=wiki,
        summary_upto=1,
        messages=[
            ChatMessage(name="DM", kind="dm", content="你在旧档案里记住了神秘黄铜钥匙与海港暗号。"),
            ChatMessage(name="周明远", kind="user", content="我去铁锚酒吧打听黄铜钥匙的消息。"),
        ],
        memory_entries=[
            MemoryEntry(
                round_start=1,
                round_end=1,
                kind="clue",
                content="黑市接头人曾提起黄铜钥匙可以打开铁锚酒吧地下室。",
                entities=["铁锚酒吧", "黄铜钥匙"],
                importance=0.9,
            )
        ],
    )
    # 故意制造 status 与 conditions 冲突以检验健康检查警告
    state.variables["status"] = {"周明远": "死亡"}

    cm = DefaultContextManager(
        world_projector=DefaultWorldStateProjector(),
        wiki_retriever=KeywordDynamicWikiRetriever(),
        memory_retriever=KeywordLongTermMemoryRetriever(),
        budget_chars=1800,
    )
    messages, report = cm.build_dm_context(state)
    sys_text = messages[0]["content"]
    assert "铁锚酒吧" in sys_text and "独眼老周" in sys_text, "动态 Wiki 应召回命中页并 1 跳扩展关联页"
    assert "黄铜钥匙" in sys_text, "长期记忆应召回相关线索条目或折叠旧历史"
    assert "绝密幕后黑手_XYZ_999" in sys_text, "发给 LLM 的原文必须保留私密设定"

    # 检查器报告必须严格脱敏且检出状态不一致与预算裁剪警告
    report_json = json.dumps(report.to_public_dict(), ensure_ascii=False)
    assert "绝密幕后黑手_XYZ_999" not in report_json
    assert "第一幕秘密大纲_OUTLINE_888" not in report_json
    assert any("状态不一致" in w for w in report.warnings)
    assert any(sec.redacted and "已脱敏" in sec.content for sec in report.sections)
    print("✅ 动态 Wiki 检索（含 1 跳扩展）、长期记忆检索与上下文检查器脱敏测试通过")


def test_pipeline_upgrade_hooks_pluggability():
    from trpg import CompanionScheduler, TRPGPipeline

    class _CustomSilentScheduler(CompanionScheduler):
        def select_speakers(self, state, rng, parsed_input=None):
            return []

    pipe = TRPGPipeline.default()
    pipe.scheduler = _CustomSilentScheduler()
    state = _coc_state()
    session = TRPGSession(state, FakeLLMClient(check_every=10), pipeline=pipe)
    evs = _collect_play(session, {"type": "say", "text": "沈阿棠，快说话！"})
    assert not any(e["type"] == "message" and e["message"]["kind"] == "character" for e in evs)
    assert any(c["implementation"] == "_CustomSilentScheduler" for c in pipe.describe())
    print("✅ 可插拔管道升级接口替换测试通过")


# -------------------- Cyberpunk RED (lite) 测试 --------------------


class _ScriptedRng:
    """按脚本顺序吐出 randint 结果的桩 RNG。"""

    def __init__(self, values):
        self._values = list(values)

    def randint(self, a, b):
        assert self._values, f"ScriptedRng 耗尽，请求范围 ({a}, {b})"
        val = self._values.pop(0)
        assert a <= val <= b, f"脚本值 {val} 超出范围 ({a}, {b})"
        return val


def test_cpred_registry_and_prompt():
    ids = {r["id"] for r in list_rulesets()}
    assert "cpred" in ids
    rs = get_ruleset("cpred")
    assert rs.gm_title == "GM"
    rules = rs.prompt_rules()
    assert "DV" in rules and "爆骰" in rules and "死亡豁免" in rules
    print("✅ Cyberpunk RED 注册表与 prompt 规则测试通过")


def test_cpred_random_sheet_formulas():
    import math

    rs = get_ruleset("cpred")
    sheet = rs.random_sheet("测试佣兵", rng=random.Random(42))
    assert sheet.ruleset == "cpred"
    assert len(sheet.attributes) == 10
    assert all(2 <= v <= 8 for v in sheet.attributes.values())
    assert sum(sheet.attributes.values()) == 62
    expected_hp = 10 + 5 * math.ceil((sheet.attributes["BODY"] + sheet.attributes["WILL"]) / 2)
    assert sheet.resources["HP"].max == expected_hp
    assert sheet.resources["HP"].current == expected_hp
    assert sheet.resources["HUM"].max == sheet.attributes["EMP"] * 10
    assert sheet.derived["重伤阈值"] == math.ceil(expected_hp / 2)
    assert sheet.derived["死亡豁免"] == sheet.attributes["BODY"]
    assert sheet.derived["死亡豁免惩罚"] == 0
    print("✅ Cyberpunk RED 随机建卡公式测试通过")


def test_cpred_skill_check_math_and_tie_fails():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")
    # REF=7, 手枪=4 -> base=11；掷 d10=5 -> total=16
    res_ok = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="手枪", dc=15),
        sheet,
        rng=_ScriptedRng([5]),
    )
    assert res_ok.total == 16 and res_ok.success is True and res_ok.outcome == "success"

    # 平手（total == DV）算失败：d10=4 -> 15 == 15 -> failure
    res_tie = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="手枪", dc=15),
        sheet,
        rng=_ScriptedRng([4]),
    )
    assert res_tie.total == 15 and res_tie.success is False and res_tie.outcome == "failure"
    print("✅ Cyberpunk RED 检定计算与平手判负测试通过")


def test_cpred_crit_fumble_and_difficulty_dv():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")
    # 自然 10 爆骰：INT=6, 感知=4 -> 10 + 6 + 6 + 4 = 26 > 21 (extreme)
    crit = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="感知", difficulty="extreme"),
        sheet,
        rng=_ScriptedRng([10, 6]),
    )
    assert crit.target_value == 21
    assert crit.total == 26 and crit.outcome == "critical" and crit.success is True
    assert crit.rolls == [10, 6]

    # 自然 1 坏骰：1 - 8 + 6 + 4 = 3 <= 13 (regular)
    fumble = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="感知", difficulty="regular"),
        sheet,
        rng=_ScriptedRng([1, 8]),
    )
    assert fumble.target_value == 13
    assert fumble.total == 3 and fumble.outcome == "fumble" and fumble.success is False
    assert fumble.rolls == [1, 8]

    # hard -> DV 17
    hard = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="感知", difficulty="hard"),
        sheet,
        rng=_ScriptedRng([7]),
    )
    assert hard.target_value == 17 and hard.success is False
    print("✅ Cyberpunk RED 爆骰/坏骰/难度 DV 映射测试通过")


def test_cpred_wound_penalty():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")
    # INT=6, 感知=4 -> base=10；先测重伤 -2
    sheet.resources["HP"].current = sheet.derived["重伤阈值"]
    res_heavy = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="感知", dc=13),
        sheet,
        rng=_ScriptedRng([5]),
    )
    assert res_heavy.total == 13  # 5 + 10 - 2
    assert res_heavy.success is False  # 平手失败
    assert "重伤-2" in res_heavy.detail

    # 再测致命伤 HP=0 -> -4
    sheet.resources["HP"].current = 0
    res_mortal = rs.resolve(
        CheckRequest(actor="陈烬", kind="skill", target="感知", dc=13),
        sheet,
        rng=_ScriptedRng([5]),
    )
    assert res_mortal.total == 11  # 5 + 10 - 4
    assert "致命伤-4" in res_mortal.detail
    print("✅ Cyberpunk RED 伤势惩罚测试通过")


def test_cpred_death_save():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")  # BODY=7
    sheet.resources["HP"].current = 0  # 不应受伤势惩罚影响
    sheet.derived["死亡豁免惩罚"] = 2

    # d10=4 + 2 = 6 < 7 -> 存活，且 resolve 不修改惩罚值
    ok = rs.resolve(
        CheckRequest(actor="陈烬", kind="save", target="死亡豁免"),
        sheet,
        rng=_ScriptedRng([4]),
    )
    assert ok.success is True and ok.total == 6 and sheet.derived["死亡豁免惩罚"] == 2

    # d10=5 + 2 = 7 == BODY -> 失败
    eq = rs.resolve(
        CheckRequest(actor="陈烬", kind="save", target="死亡豁免"),
        sheet,
        rng=_ScriptedRng([5]),
    )
    assert eq.success is False and eq.total == 7

    # 自然 10 必败（即使 BODY 很高）
    sheet.attributes["BODY"] = 12
    sheet.derived["死亡豁免惩罚"] = 0
    nat10 = rs.resolve(
        CheckRequest(actor="陈烬", kind="save", target="死亡豁免"),
        sheet,
        rng=_ScriptedRng([10]),
    )
    assert nat10.success is False and nat10.outcome == "fumble"
    print("✅ Cyberpunk RED 死亡豁免测试通过")


def test_cpred_damage_critical_injury():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")
    # 两个 6 点触发重创 +5：6+6+3 = 15 + 5 = 20
    dmg = rs.resolve(
        CheckRequest(actor="陈烬", kind="damage", dice="3d6"),
        sheet,
        rng=_ScriptedRng([6, 6, 3]),
    )
    assert dmg.total == 20 and dmg.outcome == "critical"
    assert "重创" in dmg.detail

    # 只有一个 6 点不触发重创
    normal = rs.resolve(
        CheckRequest(actor="陈烬", kind="damage", dice="3d6"),
        sheet,
        rng=_ScriptedRng([6, 4, 2]),
    )
    assert normal.total == 12 and normal.outcome == "success"
    assert "重创" not in normal.detail
    print("✅ Cyberpunk RED 伤害重创测试通过")


def test_cpred_sanity_humanity_loss():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")  # HUM=70, EMP=7
    res = rs.resolve(
        CheckRequest(actor="陈烬", kind="sanity", dice="2d6"),
        sheet,
        rng=_ScriptedRng([6, 5]),
    )
    assert res.total == 11
    assert sheet.resources["HUM"].current == 59
    assert sheet.attributes["EMP"] == 5
    assert res.applied
    print("✅ Cyberpunk RED 人性流失测试通过")


def test_cpred_apply_change_thresholds_and_cyberpsychosis():
    rs = get_ruleset("cpred")
    sheet = rs.default_sheet("陈烬")  # HP=45, 重伤阈值=23, HUM=70, EMP=7

    # 降至重伤
    rs.apply_change(sheet, SheetChange(actor="陈烬", stat="HP", op="set", value="20"))
    assert "重伤" in sheet.conditions and "致命伤" not in sheet.conditions
    assert all("死亡" not in c for c in sheet.conditions)

    # 降至 0 -> 致命伤（且不含“死亡”字样）
    rs.apply_change(sheet, SheetChange(actor="陈烬", stat="HP", op="set", value="0"))
    assert "致命伤" in sheet.conditions and "重伤" not in sheet.conditions
    assert all("死亡" not in c for c in sheet.conditions)

    # 治疗到高于阈值 -> 移除两个状态
    rs.apply_change(sheet, SheetChange(actor="陈烬", stat="HP", op="set", value="30"))
    assert "重伤" not in sheet.conditions and "致命伤" not in sheet.conditions

    # HUM 下降 -> EMP 同步下降；归零 -> 赛博精神病
    msg1 = rs.apply_change(sheet, SheetChange(actor="陈烬", stat="HUM", op="add", value="-15"))
    assert sheet.resources["HUM"].current == 55 and sheet.attributes["EMP"] == 5
    assert "EMP" in msg1

    rs.apply_change(sheet, SheetChange(actor="陈烬", stat="HUM", op="set", value="0"))
    assert sheet.attributes["EMP"] == 0 and "赛博精神病" in sheet.conditions
    print("✅ Cyberpunk RED HP 阈值与人性/赛博精神病变更测试通过")


def test_cpred_module_loading_and_no_secrets_leak():
    mods = {m["id"]: m for m in list_modules()}
    assert "cpred_neon_debt" in mods
    assert "secrets" not in mods["cpred_neon_debt"]
    mod = load_module("cpred_neon_debt")
    assert mod.ruleset == "cpred"
    assert mod.secrets.strip() != ""
    assert mod.persona.sheet is not None and mod.persona.sheet.ruleset == "cpred"
    assert len(mod.companions) >= 1 and mod.companions[0].sheet is not None
    print("✅ Cyberpunk RED 模组《霓虹旧债》加载与脱敏测试通过")


def test_preset_wikis_loading_and_merge():
    from writing_assistant import WikiPage, WorldWiki
    from trpg.preset_wikis import (
        build_world_wiki_from_preset,
        list_preset_wikis,
        merge_preset_into_wiki,
    )

    presets = {p["id"]: p for p in list_preset_wikis()}
    assert {"coc7_mythos", "dnd5e_fantasy", "cpred_neon"} <= set(presets.keys())
    for pid in ("coc7_mythos", "dnd5e_fantasy", "cpred_neon"):
        wiki = build_world_wiki_from_preset(pid)
        assert len(wiki.pages) >= 5
        assert wiki.overview_page() is not None
        assert len(wiki.world_rules()) >= 1

    # merge 保留已有自定义页面，仅补充缺失页
    custom = WorldWiki(title="自定义战役")
    custom.upsert_page(WikiPage(title="我的自定义据点", category="地点", content="玩家自建据点。"))
    merged, added = merge_preset_into_wiki(custom, "dnd5e_fantasy", mode="merge")
    assert added >= 5
    assert merged.find_by_title("我的自定义据点") is not None
    assert merged.find_by_title("剑与魔法边境世界总览") is not None

    # 再次 merge 同预埋不应重复添加
    merged2, added2 = merge_preset_into_wiki(merged, "dnd5e_fantasy", mode="merge")
    assert added2 == 0

    # replace 模式彻底替换
    replaced, count = merge_preset_into_wiki(merged2, "cpred_neon", mode="replace")
    assert count >= 5 and replaced.find_by_title("我的自定义据点") is None
    print("✅ 预埋基础世界观 Wiki 加载与合并/替换测试通过")


def test_cpred2049_variant_and_default_wiki():
    from trpg.preset_wikis import build_world_wiki_from_preset, default_preset_for_ruleset
    from trpg.rules.cpred import CyberpunkRed2049Ruleset, CyberpunkRedRuleset

    meta = {item["id"]: item for item in list_rulesets()}
    assert "cpred2049" in meta
    assert meta["cpred2049"]["name"] == "赛博朋克 RED（2049）"
    assert meta["cpred2049"]["gm_title"] == "GM"
    assert "cpred" in meta, "原 RED（2045）必须继续保留"

    variant = get_ruleset("cpred2049")
    base = get_ruleset("cpred")
    assert isinstance(variant, CyberpunkRed2049Ruleset)
    assert isinstance(variant, CyberpunkRedRuleset)
    assert variant.id == "cpred2049"
    assert variant.prompt_rules() == base.prompt_rules()
    assert variant.gm_title == base.gm_title

    sheet = variant.default_sheet("阿岚")
    base_sheet = base.default_sheet("阿岚")
    assert sheet.ruleset == "cpred2049"
    assert sheet.model_dump(exclude={"ruleset"}) == base_sheet.model_dump(exclude={"ruleset"})

    req = CheckRequest(actor="阿岚", kind="skill", target="感知", difficulty="hard")
    variant_result = variant.resolve(req, sheet, rng=_ScriptedRng([10, 6]))
    base_result = base.resolve(req, base_sheet, rng=_ScriptedRng([10, 6]))
    assert variant_result.model_dump() == base_result.model_dump()
    changed = variant.apply_change(
        sheet,
        SheetChange(actor="阿岚", stat="HUM", op="add", value="-30"),
        rng=_ScriptedRng([]),
    )
    assert "EMP" in changed

    assert default_preset_for_ruleset("cpred2049") == "cpred_shenlong_2049"
    assert default_preset_for_ruleset("cpred") == "cpred_neon"
    wiki = build_world_wiki_from_preset("cpred_shenlong_2049")
    assert wiki.title == "赛博朋克：潜龙腾渊"
    assert len(wiki.pages) == 134
    assert len(wiki.pages_by_category("概况")) == 1
    assert wiki.overview_page() is not None
    assert "各方状态" in wiki.overview_page().content
    assert "矛盾与待考" in wiki.overview_page().content

    # 不显式传 preset_wiki_id 时，开团自动加载 2049 默认预埋
    state = SessionState(
        title="2049默认预埋测试",
        ruleset="cpred2049",
        persona=Persona(name="阿岚", description="测试角色", sheet=sheet),
    )
    session = TRPGSession(state, FakeLLMClient())
    events = list(session.play({"type": "start"}))
    assert state.prep_done is True
    assert state.preset_wiki_id == "cpred_shenlong_2049"
    assert state.wiki is not None and len(state.wiki.pages) == 134
    assert any(ev["type"] == "wiki_updated" for ev in events)

    # cpred2049 的开局模组：新规则集下可见，静态内容完整，开局不崩溃
    from trpg.modules import load_module

    landing = load_module("cpred2049_101_v02")
    assert landing is not None
    assert landing.ruleset == "cpred2049"
    assert landing.title == "康陶 · 夜之城外勤组 v0.2"
    assert landing.persona.name == "101"
    assert "外事保卫部队" in landing.persona.description
    assert landing.persona.sheet is not None
    assert landing.persona.sheet.ruleset == "cpred2049"
    assert landing.persona.sheet.skills["长枪"] == 6
    assert landing.persona.sheet.skills["驾驶"] == 4
    assert not landing.persona.sheet.inventory and landing.launch["issues"]
    assert landing.persona.sheet.resources["HP"].max == 45
    assert len(landing.companions) == 1
    kira = landing.companions[0]
    assert kira.name == "凯瑟琳·沃德" and kira.ruleset == "cpred2049"
    assert kira.sheet is not None and kira.sheet.ruleset == "cpred2049"
    assert "NCPD" in kira.sheet.notes and kira.sheet.skills["自动射击"] == 3
    assert "汽修厂" in landing.launch["todos"][1]["title"]
    assert "海伍德工业区" in landing.launch["todos"][1]["location"] and "2049年1月1日" in landing.scenario
    landing_state = SessionState(
        title=landing.title,
        ruleset=landing.ruleset,
        module_id=landing.id,
        scenario=landing.scenario,
        secrets=landing.secrets,
        persona=landing.persona,
        characters=landing.companions,
    )
    landing_events = list(TRPGSession(landing_state, FakeLLMClient()).play({"type": "start"}))
    assert landing_state.prep_done is True
    assert landing_state.preset_wiki_id == "cpred_shenlong_2049"
    assert landing_state.wiki is not None and len(landing_state.wiki.pages) == 134
    assert any(ev["type"] == "wiki_updated" for ev in landing_events)
    print("✅ 赛博朋克 RED（2049）变体与默认预埋 Wiki 测试通过")


def test_campaign_prep_outline_and_wiki_lookup():
    from trpg.prompts import build_dm_messages

    state = SessionState(
        title="备团测试",
        ruleset="cpred",
        scenario="霓虹港暴雨夜，佣兵需要取回失窃芯片。",
        secrets="中间人老铁计划在交货点灭口。",
        persona=Persona(name="陈烬", description="独行佣兵", sheet=get_ruleset("cpred").default_sheet("陈烬")),
    )
    client = FakeLLMClient()
    sess = TRPGSession(state, client)
    events = list(sess.play({"type": "start"}))

    # 备团自动加载了 cpred 预埋世界观，并生成隐式大纲与重点查阅页
    assert state.prep_done is True
    assert state.preset_wiki_id == "cpred_neon"
    assert state.wiki is not None and len(state.wiki.pages) >= 5
    assert "第一幕" in state.dm_outline
    assert len(state.prepared_wiki_pages) >= 2

    # 公开 state 事件绝不能泄露 dm_outline 或 secrets
    state_events = [e for e in events if e["type"] == "state"]
    assert state_events
    for ev in state_events:
        assert "dm_outline" not in ev["state"]
        assert "secrets" not in ev["state"]

    # DM 每轮 prompt 必须同时注入隐式故事大纲与备团查阅档案
    dm_msgs = build_dm_messages(state)
    sys_content = dm_msgs[0]["content"]
    assert "隐式故事大纲" in sys_content and "第一幕" in sys_content
    assert "备团重点查阅档案" in sys_content
    print("✅ DM 开团前隐式备团（大纲 + 基础 Wiki 查阅 + 脱敏）测试通过")


# -------------------- LangGraph 状态图门禁与统一角色库测试 --------------------


def _build_minimal_st_png(card_payload: dict, keyword: str = "chara") -> bytes:
    """用标准库构造最小合法 PNG 二进制流并写入 SillyTavern tEXt Base64 角色卡块。"""
    import base64
    import struct
    import zlib

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I4s", len(data), ctype) + data + struct.pack(">I", crc)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    b64 = base64.b64encode(json.dumps(card_payload, ensure_ascii=False).encode("utf-8"))
    text_chunk = _chunk(b"tEXt", keyword.encode("latin1") + b"\x00" + b64)
    idat = _chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
    iend = _chunk(b"IEND", b"")
    return sig + ihdr + text_chunk + idat + iend


def test_langgraph_spec_and_mermaid():
    from trpg import get_trpg_graph_spec

    spec = get_trpg_graph_spec()
    assert spec["engine"] == "langgraph"
    assert spec["phases"] == ["idle", "awaiting_roll", "ended"]
    assert spec["gate_modes"] == ["soft", "strict"]
    gate_nodes = {g["node"] for g in spec["gates"]}
    assert gate_nodes == {
        "entry_gate",
        "check_dispatch_gate",
        "pc_vital_gate",
        "companion_schedule_gate",
    }
    assert gate_nodes <= set(spec["nodes"])
    assert {"context_assemble", "validate_patch", "dismiss_checks"} <= set(spec["nodes"])
    assert len(spec["components"]) == 11
    comp_keys = {c["key"] for c in spec["components"]}
    assert {
        "input_classifier",
        "world_projector",
        "wiki_retriever",
        "memory_retriever",
        "memory_maintainer",
        "context_manager",
        "validator",
        "scheduler",
        "adversary_engine",
        "trajectory_observer",
        "phase_pacer",
    } == comp_keys
    assert any(e["conditional"] for e in spec["edges"])
    for node_name in gate_nodes:
        assert node_name in spec["mermaid"]
    print("✅ LangGraph 状态图拓扑、11大可升级组件与 Mermaid 可视化测试通过")


def test_langgraph_pending_check_and_duplicate_start_gates():
    fake = FakeLLMClient(check_every=1, chunk_size=8)
    state = _coc_state(auto_roll=False)
    state.gate_mode = "strict"
    session = TRPGSession(state, fake, rng=random.Random(101))

    # 空检定门禁：无待检定时 roll 被拦截
    ev_empty_roll = _collect_play(session, {"type": "roll"})
    assert any(e["type"] == "gate_blocked" and e["code"] == "no_pending_checks" for e in ev_empty_roll)

    # 玩家行动触发待检定 -> check_dispatch_gate 挂起回合且锁定 awaiting_roll
    ev_say = _collect_play(session, {"type": "say", "text": "我撬开灯塔底层的锈锁。"})
    assert any(e["type"] == "check_required" for e in ev_say)
    assert state.phase == "awaiting_roll"
    assert len(state.pending_checks) == 1
    assert "check_dispatch_gate" in state.last_graph_trace
    assert "companions_act" not in state.last_graph_trace
    assert state.round == 0

    # 严格待检定挂起门禁：未掷骰前严禁 say / continue / speak，且绝不调用 LLM
    calls_before = len(fake.calls)
    for blocked_act in (
        {"type": "say", "text": "试图绕过检定继续走"},
        {"type": "continue"},
        {"type": "speak", "character": "沈阿棠"},
    ):
        ev_blk = _collect_play(session, blocked_act)
        assert any(
            e["type"] == "gate_blocked" and e["code"] == "pending_checks_locked" for e in ev_blk
        ), f"动作 {blocked_act} 应被严格待检定门禁拦截"
    assert len(fake.calls) == calls_before, "门禁拦截后不应触发任何 LLM 调用"
    assert state.round == 0

    # 传入不存在的 check_id 也应被空检定门禁拒绝
    ev_bad_id = _collect_play(session, {"type": "roll", "check_ids": ["non_existent_id"]})
    assert any(e["type"] == "gate_blocked" and e["code"] == "no_pending_checks" for e in ev_bad_id)

    # 正常 roll 结算 -> 解锁回 idle 并完成后续演绎与回合递增
    ev_roll = _collect_play(session, {"type": "roll"})
    assert any(e["type"] == "check_result" for e in ev_roll)
    assert state.pending_checks == []
    assert state.phase == "idle"
    assert state.round == 1

    # 重复开团门禁：已有消息/回合的会话拒绝重复 start
    ev_dup_start = _collect_play(session, {"type": "start"})
    assert any(e["type"] == "gate_blocked" and e["code"] == "already_started" for e in ev_dup_start)
    print("✅ LangGraph 待检定挂起门禁、空检定门禁与重复开团门禁测试通过")


def test_langgraph_pc_vital_ended_gate_reopen_and_undo():
    class _LethalDMClient(FakeLLMClient):
        def chat_completion_stream(self, messages, temperature=0.7, max_tokens=None):
            sys_prompt = messages[0]["content"] if messages else ""
            if "扮演" in sys_prompt and "仅输出该角色" in sys_prompt:
                yield "沈阿棠惊呼一声。"
                return
            yield "不可名状的低语击碎了你的理智。\n<<<STATE>>>\n"
            yield json.dumps(
                {
                    "state_changes": [{"target": "周明远", "field": "status", "value": "永久疯狂"}],
                    "sheet_changes": [{"actor": "周明远", "stat": "SAN", "op": "set", "value": "0"}],
                    "check_requests": [],
                    "suggested_actions": [],
                },
                ensure_ascii=False,
            )

    state = _coc_state(auto_roll=False)
    state.gate_mode = "strict"
    session = TRPGSession(state, _LethalDMClient(), rng=random.Random(202))

    ev_lethal = _collect_play(session, {"type": "say", "text": "我直视祭坛中央的裂隙。"})
    assert state.phase == "ended"
    assert "永久疯狂" in state.ended_reason
    assert "pc_vital_gate" in state.last_graph_trace
    # 触发主角终局门禁时应跳过同伴常规闲聊
    assert "companions_act" not in state.last_graph_trace
    assert any(
        e["type"] == "message" and "终局通告" in e["message"]["content"] for e in ev_lethal
    )

    # 终局门禁：phase == 'ended' 时拦截后续常规行动
    ev_blocked = _collect_play(session, {"type": "say", "text": "我还想继续调查"})
    assert any(e["type"] == "gate_blocked" and e["code"] == "session_ended" for e in ev_blocked)

    # reopen 显式解除终局锁定
    ev_reopen = _collect_play(session, {"type": "reopen"})
    assert state.phase == "idle"
    assert state.ended_reason == ""
    assert any(
        e["type"] == "message" and "解除终局门禁" in e["message"]["content"] for e in ev_reopen
    )

    # 再次触发终局并测试 undo_last_turn 可回退终局 phase
    _collect_play(session, {"type": "say", "text": "再次直视深渊。"})
    assert state.phase == "ended"
    assert session.undo_last_turn() is True
    assert state.phase == "idle"
    print("✅ LangGraph 主角终局门禁、reopen 解锁与撤销回退测试通过")


def test_unified_character_library_and_multi_format_importers():
    from trpg import (
        CardStore,
        CharacterLibrary,
        character_from_persona,
        character_from_story_character,
        character_from_wiki_page,
        character_to_persona,
        character_to_story_character,
        character_to_wiki_page,
        import_characters_from_bytes,
        import_characters_unified,
    )
    from writing_assistant import WikiPage, WorldWiki

    tmp_root = Path(tempfile.mkdtemp(prefix="trpg_charlib_"))
    try:
        lib = CharacterLibrary(tmp_root)
        legacy_store = CardStore(tmp_root)

        # 1. SillyTavern V2 JSON 导入
        st_v2 = {
            "spec": "chara_card_v2",
            "data": {
                "name": "艾琳娜",
                "description": "流浪占星师",
                "personality": "神秘温和",
                "first_mes": "星辰今晚有些躁动。",
                "tags": ["占星", "法师"],
                "extensions": {"talkativeness": 0.8},
            },
        }
        r_st = import_characters_unified(json.dumps(st_v2, ensure_ascii=False))
        assert r_st.detected_format == "sillytavern"
        assert len(r_st.characters) == 1 and r_st.characters[0].name == "艾琳娜"
        lib.save(r_st.characters[0])
        # 与旧 CardStore 100% 互通
        assert legacy_store.load("艾琳娜") is not None

        # 2. SillyTavern PNG 图片嵌入块导入
        png_bytes = _build_minimal_st_png(
            {
                "spec": "chara_card_v2",
                "data": {
                    "name": "渡鸦",
                    "description": "夜之城情报贩子",
                    "personality": "机警多疑",
                    "first_mes": "想要情报？先亮出你的诚意。",
                },
            }
        )
        r_png = import_characters_from_bytes(png_bytes, filename="raven.png", ruleset_hint="cpred")
        assert r_png.detected_format == "sillytavern_png"
        assert r_png.characters[0].name == "渡鸦"
        assert r_png.characters[0].source_format == "sillytavern_png"
        lib.save(r_png.characters[0])

        # 3. 骰娘 .st 录卡属性串（自动识别 CoC7）
        r_dice = import_characters_unified(
            ".st 顾清河 STR50 CON55 SIZ60 DEX65 POW70 HP11/11 SAN70/99 侦查75 图书馆使用70"
        )
        assert r_dice.detected_format == "st_dice"
        c_dice = r_dice.characters[0]
        assert c_dice.name == "顾清河" and c_dice.ruleset == "coc7" and c_dice.kind == "pc"
        assert c_dice.sheet is not None
        assert c_dice.sheet.attributes["STR"] == 50 and c_dice.sheet.skills["侦查"] == 75
        assert c_dice.sheet.resources["SAN"].current == 70
        lib.save(c_dice)

        # 4. 结构化 Markdown 混排 .st（自动识别 cpred 并建表）
        md_text = (
            "# 零点\n"
            "- 定位：同伴\n"
            "- 性格：嘴毒心细\n"
            "- 阵营：来生酒吧, 自由黑客\n"
            "- 标签：黑客, 赛博\n"
            ".st INT8 TECH8 EMP6 HP40/40 电子安防6\n"
            "潜伏在沃森区旧网边缘的窜网使。"
        )
        r_md = import_characters_unified(md_text)
        assert r_md.detected_format == "markdown"
        c_md = r_md.characters[0]
        assert c_md.name == "零点" and c_md.kind == "companion" and c_md.ruleset == "cpred"
        assert c_md.sheet is not None and c_md.sheet.attributes["TECH"] == 8
        assert c_md.sheet.resources["HUM"].current == 60
        assert "来生酒吧" in c_md.affiliations
        lib.save(c_md)

        # 5. 世界 Wiki 可逆 Markdown 批量提取「角色」页（忽略非角色页）
        wiki = WorldWiki(title="测试设定维基")
        wiki.upsert_page(
            WikiPage(
                title="老铁叔",
                category="角色",
                infobox={"species": "人类", "status": "存活", "affiliations": ["海伍德帮"]},
                content="海伍德街头老牌中间人。",
            )
        )
        wiki.upsert_page(WikiPage(title="霓虹港", category="地点", content="港口工业区。"))
        r_wiki = import_characters_unified(wiki.to_markdown_editable())
        assert r_wiki.detected_format == "wiki_markdown"
        assert len(r_wiki.characters) == 1 and r_wiki.characters[0].name == "老铁叔"
        lib.save(r_wiki.characters[0])

        # 6. 批量 JSON（混合纯 CharacterSheet 与写作引擎 StoryCharacter）
        batch_payload = {
            "characters": [
                {
                    "name": "索林",
                    "ruleset": "dnd5e",
                    "attributes": {"STR": 16, "DEX": 12, "CON": 14, "INT": 10, "WIS": 12, "CHA": 8},
                    "resources": {"HP": 13},
                    "derived": {"AC": 16},
                },
                {
                    "name": "白鸦夫人",
                    "species": "半精灵",
                    "status": "存活",
                    "abilities": ["幻术", "读心"],
                    "goals": ["夺回秘典"],
                    "description": "隐居高塔的秘术学者。",
                },
            ]
        }
        r_batch = import_characters_unified(json.dumps(batch_payload, ensure_ascii=False))
        assert r_batch.detected_format == "batch_json" and len(r_batch.characters) == 2
        for c in r_batch.characters:
            lib.save(c)

        # 7. LLM 设定直出锻造 + 自动建表（FakeLLMClient 离线）
        r_forge = import_characters_unified(
            "一位背负银剑的落魄骑士，沉默寡言但重诺。",
            format_hint="forge",
            ruleset_hint="dnd5e",
            kind_hint="pc",
            client=FakeLLMClient(),
            generate_sheet=True,
        )
        assert r_forge.detected_format == "forge"
        assert r_forge.characters[0].sheet is not None
        assert r_forge.characters[0].sheet.ruleset == "dnd5e"

        # 8. 统一检索过滤与跨模块互转校验
        assert len(lib.list_all(kind="pc", ruleset="coc7")) == 1
        assert len(lib.list_all(kind="companion", ruleset="cpred")) == 2
        assert len(lib.list_all(query="窜网使")) == 1
        assert len(lib.list_all(tag="黑客")) == 1

        p_view = character_to_persona(c_dice)
        assert p_view.name == "顾清河" and p_view.sheet is not None
        assert character_from_persona(p_view).name == "顾清河"

        wp_view = character_to_wiki_page(c_md)
        assert wp_view.category == "角色" and "来生酒吧" in wp_view.infobox.get("affiliations", [])
        assert character_from_wiki_page(wp_view).name == "零点"

        sc_view = character_to_story_character(lib.get("白鸦夫人"))
        assert sc_view.species == "半精灵" and "幻术" in sc_view.abilities
        assert character_from_story_character(sc_view).name == "白鸦夫人"

        assert lib.delete("老铁叔") is True
        assert lib.get("老铁叔") is None
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    print("✅ 统一角色库 CRUD、旧卡库互通与 7 种角色导入格式测试通过")


def test_trpg_adversary_clock_anti_hallucination_ooc_and_redaction():
    from writing_assistant import AdversaryClock, AdversaryUpdate

    # 1. 开团备团自动装载幕后时钟，且公开状态与 SSE 严格剥离 secret_agenda 与未揭露真名
    fake = FakeLLMClient(check_every=10, chunk_size=12)
    state = _coc_state(auto_roll=False)
    session = TRPGSession(state, fake, rng=random.Random(505))
    start_evs = _collect_play(session, {"type": "start"})
    assert len(state.adversary_clocks) == 1
    pub_json = json.dumps(session._public_state(), ensure_ascii=False)
    assert "SECRET_VILLAIN_AGENDA_NEVER_LEAK" not in pub_json
    assert "暗影幕后主使" not in pub_json
    assert "暗处窥视者" in pub_json
    for ev in start_evs:
        if ev["type"] == "state":
            assert "SECRET_VILLAIN_AGENDA_NEVER_LEAK" not in json.dumps(ev, ensure_ascii=False)

    # 检查器报告也严禁泄露幕后阴谋
    insp_json = json.dumps(session.inspect_context(), ensure_ascii=False)
    assert "SECRET_VILLAIN_AGENDA_NEVER_LEAK" not in insp_json

    # 2. 防幻觉：DM 补丁中未登记的虚空势力被拦截，合法势力单步进度被 clamp
    class _EvilHallucinationDM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield (
                '巷口雾气翻涌。\n<<<STATE>>>\n'
                '{"adversary_updates":['
                '{"name":"虚空银河帝国","progress_delta":3},'
                '{"name":"暗影幕后主使","progress_delta":99,"alertness_delta":0.9,"omen":"旧港码头多了陌生人影"}'
                ']}'
            )

        def chat_completion(self, messages, temperature=0.85):
            return "嗯，好像有点不对。"

    state.characters[0].talkativeness = 0.0
    sess2 = TRPGSession(state, _EvilHallucinationDM(), rng=random.Random(506))
    evs2 = _collect_play(sess2, {"type": "say", "text": "我悄悄观察巷口。"})
    assert any(
        e["type"] == "validation_report" and e["report"]["rejected_count"] >= 1 and e["report"]["corrected_count"] >= 1
        for e in evs2
    )
    assert len(state.adversary_clocks) == 1, "严禁虚空创建新势力时钟"
    assert state.adversary_clocks[0].progress == 1, "单轮进度暴走 +99 应被 clamp 为 +1"
    assert state.adversary_clocks[0].last_public_omen == "旧港码头多了陌生人影"

    # 3. OOC 修正：本轮绝不自动推进势能，且允许一次性大幅回退
    class _OOCRollbackDM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield (
                '好的，按你的修正退回警觉度与进度。\n<<<STATE>>>\n'
                '{"adversary_updates":[{"name":"暗影幕后主使","progress_delta":-1,"alertness_delta":-0.5}]}'
            )

    sess3 = TRPGSession(state, _OOCRollbackDM(), rng=random.Random(507))
    _collect_play(sess3, {"type": "correct", "text": "还没被发现，把警觉度和进度退回去"})
    assert state.adversary_clocks[0].progress == 0
    assert state.adversary_clocks[0].charge == 0.0

    # 4. 非门禁：即使时钟走满进入 climax，session.phase 仍为 idle，绝不死锁
    state.auto_roll = True
    state.adversary_clocks[0].progress = state.adversary_clocks[0].max_segments - 1
    state.adversary_clocks[0].cooldown = 0
    state.adversary_clocks[0].charge = 0.95
    sess4 = TRPGSession(state, FakeLLMClient(check_every=10), rng=random.Random(508))
    evs4 = _collect_play(sess4, {"type": "say", "text": "我大喊着冲向码头。"})
    assert state.adversary_clocks[0].status == "climax"
    assert state.phase == "idle", "反派时钟满格绝不能锁定为 ended 死板门禁"
    assert any(e["type"] == "adversary_tick" for e in evs4)

    # 5. undo_last_turn 完整回退时钟
    assert sess4.undo_last_turn() is True
    assert state.adversary_clocks[0].status == "active"
    assert state.adversary_clocks[0].progress == state.adversary_clocks[0].max_segments - 1
    print("✅ TRPG 耦合反派时钟（防剧透 / 防虚空造势力 / OOC 冻结回退 / 满格非门禁 / 撤销）测试通过")


def test_trpg_observable_trajectory_no_overconstraint_and_ooc_override():
    """TRPG 低维状态轨迹：零 LLM 负担、防剧透、OOC 静默纠偏、转向退让与撤销回滚。"""
    from writing_assistant import AdversaryClock
    from trpg.pipeline import DefaultTrajectoryController, RuleBasedInputClassifier

    state = _coc_state(auto_roll=True)
    state.secrets = "SUPER_SECRET_TRAJ_CHECK"
    state.dm_outline = "SECRET_OUTLINE_TRAJ_CHECK"
    state.adversary_clocks = [
        AdversaryClock(
            name="未揭露邪教真名",
            public_alias="暗处人影",
            revealed=False,
            goal="毁灭灯塔",
            secret_agenda="SECRET_AGENDA_TRAJ_CHECK",
            progress=2,
            max_segments=6,
            alertness=0.5,
        )
    ]
    state.characters[0].talkativeness = 0.0
    sess = TRPGSession(state, FakeLLMClient(check_every=10), rng=random.Random(601))

    # 1. 开团 start 不经 end_round（0 点）；第 1 次行动回合结束仅 1 个点，不提前强加趋势
    _collect_play(sess, {"type": "start"})
    assert len(state.observable_trace) == 0
    _collect_play(sess, {"type": "say", "text": "清晨我在旅馆休息喝茶，观察窗外微风。"})
    assert len(state.observable_trace) == 1
    ctrl = DefaultTrajectoryController()
    assert ctrl.format_dm_context(state) == ""

    # 2. 第 2 次行动回合结束后形成延迟趋势，注入优先级为 62，且绝不含私密/反派真名/检定触发词
    _collect_play(sess, {"type": "say", "text": "我拔出匕首冲向旧仓库，警报骤响，危机逼近！"})
    assert len(state.observable_trace) == 2
    msgs, report = sess._assemble_dm_context()
    traj_secs = [s for s in report.sections if s.key == "observable_trajectory"]
    assert len(traj_secs) == 1 and traj_secs[0].priority == 62
    sys_prompt = msgs[0]["content"]
    assert "压力s:" in sys_prompt and "⇢" in sys_prompt
    for secret in ("未揭露邪教真名", "SECRET_AGENDA_TRAJ_CHECK"):
        assert secret not in json.dumps([s.model_dump() for s in state.observable_trace], ensure_ascii=False)
    for forbidden in ("→ 成功", "→ 失败", "→ 大成功", "→ 大失败", "检定结果"):
        assert forbidden not in traj_secs[0].content

    # 3. 玩家自然语言节奏修正 -> 识别为 correction，当轮彻底静默不注入旧惯性，且原地回调最新快照
    classifier = RuleBasedInputClassifier()
    parsed = classifier.classify("气氛太紧了，现在其实很安全，大家在休息", state)
    assert parsed.intent == "correction"
    assert ctrl.format_dm_context(state, parsed_input=parsed) == ""
    _collect_play(sess, {"type": "say", "text": "气氛太紧了，现在其实很安全，大家在休息"})
    assert len(state.observable_trace) == 2, "OOC 修正不应追加虚假推进步"
    assert state.observable_trace[-1].note == "玩家修正"
    assert state.observable_trace[-1].tension_s <= 0.25

    # 4. 开关关闭时 100% 静默
    state.trajectory_enabled = False
    assert ctrl.format_dm_context(state) == ""
    state.trajectory_enabled = True

    # 5. undo_last_turn 完整回滚轨迹
    prev_len = len(state.observable_trace)
    _collect_play(sess, {"type": "say", "text": "我决定继续深入地下室调查。"})
    assert len(state.observable_trace) == prev_len + 1
    assert sess.undo_last_turn() is True
    assert len(state.observable_trace) == prev_len
    print("✅ TRPG 低维状态延迟轨迹（防过度约束 / 防剧透 / OOC 静默纠偏 / 撤销）测试通过")


def test_trpg_phase_pacer_beta_toggle_ooc_and_redaction():
    """TRPG 相变节拍器（测试特性 Beta）：Round 0 静默、防剧透、OOC 降压/关闭、全局开关与撤销。"""
    from writing_assistant import AdversaryClock, set_global_pacer_enabled
    from trpg.pipeline import DefaultPhasePacerController, RuleBasedInputClassifier

    try:
        set_global_pacer_enabled(True)
        state = _coc_state(auto_roll=True)
        state.secrets = "SECRET_PACER_KP_ONLY"
        state.dm_outline = "SECRET_PACER_OUTLINE"
        state.adversary_clocks = [
            AdversaryClock(
                name="未揭露反派真名XYZ",
                public_alias="暗影",
                revealed=False,
                goal="吞没旧港",
                secret_agenda="SECRET_PACER_AGENDA",
                progress=3,
                max_segments=6,
                alertness=0.6,
            )
        ]
        state.characters[0].talkativeness = 0.0
        sess = TRPGSession(state, FakeLLMClient(check_every=10), rng=random.Random(701))
        ctrl = DefaultPhasePacerController()

        # 1. 开团 Round 0 静默，绝不打扰开场叙事
        _collect_play(sess, {"type": "start"})
        assert ctrl.format_dm_context(state) == ""

        # 2. 推进回合后压力 s 累进并进入 priority=61 段落，且严禁泄露私密或篡改门禁 phase
        _collect_play(sess, {"type": "say", "text": "警报骤响，黑影持枪包围，危机逼近！"})
        assert state.round == 1 and state.phase == "idle"
        assert state.pacer_state.pressure_s > 0.18
        msgs, report = sess._assemble_dm_context()
        pacer_secs = [s for s in report.sections if s.key == "phase_pacer"]
        assert len(pacer_secs) == 1 and pacer_secs[0].priority == 61
        assert "当前压力参数 s=" in msgs[0]["content"]
        for secret in ("未揭露反派真名XYZ", "SECRET_PACER_AGENDA", "SECRET_PACER_KP_ONLY"):
            assert secret not in json.dumps(state.pacer_state.to_public_dict(), ensure_ascii=False)
            assert secret not in pacer_secs[0].content

        # 3. 自然语言节奏纠偏 -> 识别为 correction、当轮静默并下调 pressure_s
        state.pacer_state.pressure_s = 0.62
        state.pacer_state.sync_regime()
        classifier = RuleBasedInputClassifier()
        parsed = classifier.classify("高潮太早了，先别收尾，大家在安全旅馆休息", state)
        assert parsed.intent == "correction"
        assert ctrl.format_dm_context(state, parsed_input=parsed) == ""
        _collect_play(sess, {"type": "say", "text": "高潮太早了，先别收尾，大家在安全旅馆休息"})
        assert state.pacer_state.pressure_s < 0.62

        # 4. 全局关闭总开关立即 100% 静默
        set_global_pacer_enabled(False)
        assert ctrl.format_dm_context(state) == ""
        set_global_pacer_enabled(True)

        # 5. undo_last_turn 可完整回滚压力值
        prev_s = state.pacer_state.pressure_s
        _collect_play(sess, {"type": "say", "text": "我冲进燃烧的仓库搏斗！"})
        assert state.pacer_state.pressure_s > prev_s
        assert sess.undo_last_turn() is True
        assert state.pacer_state.pressure_s == prev_s

        # 6. 玩家发送“关闭节拍器” -> 自动关闭本局测试特性
        _collect_play(sess, {"type": "say", "text": "关闭节拍器"})
        assert state.pacer_enabled is False
        assert ctrl.format_dm_context(state) == ""
    finally:
        set_global_pacer_enabled(None)
    print("✅ TRPG 相变节拍器（测试特性 Beta / 静默 / OOC 降压关闭 / 防剧透 / 撤销）测试通过")


def test_all_18_swarm_bug_fixes_and_features():
    """全面回归验证《DM-KP 跑团引擎问题清单》BUG-002~007、DEF-001~004、ENH-001~004 与 FEAT-001~003。"""
    from trpg import (
        AssetUpdate,
        LongTermProject,
        MemoryEntry,
        ScheduledAppointment,
        SessionPatch,
        StatePatch,
        add_todo,
        advance_game_clock,
        apply_asset_updates,
        ask_terminal_assistant,
        build_terminal_dashboard,
        compute_equipment_modifiers,
        register_asset,
        update_todo,
    )
    from trpg.pipeline import (
        DefaultCompanionScheduler,
        DefaultStateChangeValidator,
        RuleBasedInputClassifier,
    )
    from trpg.prompts import build_character_messages, build_prep_messages
    from trpg.rules.cpred import (
        build_cpred_role_sheet,
        list_cpred_role_templates,
        validate_cpred_sheet_budget,
    )

    # BUG-002：攻击检定武器别名（输入“步枪”必须按“长枪”而非“手枪”结算）
    cp_rs = get_ruleset("cpred")
    cp_sheet = cp_rs.default_sheet("测试手")
    cp_sheet.skills["手枪"] = 0
    cp_sheet.skills["长枪"] = 6
    res_rifle = cp_rs.resolve(
        CheckRequest(actor="测试手", kind="attack", target="步枪", dc=13),
        cp_sheet,
        rng=random.Random(1),
    )
    assert "长枪(6)" in res_rifle.detail and "手枪" not in res_rifle.detail

    # BUG-003：“侦察”在三套规则集均正确映射不被拦截
    assert cp_rs.resolve_canonical_skill("侦察", cp_sheet)[0] == "感知"
    assert get_ruleset("dnd5e").resolve_canonical_skill("侦察", get_ruleset("dnd5e").default_sheet("艾琳"))[0] == "察觉"
    assert get_ruleset("coc7").resolve_canonical_skill("侦察", get_ruleset("coc7").default_sheet("林墨"))[0] == "侦查"

    # BUG-006：普通角色台词绝不误触发 OOC
    clf = RuleBasedInputClassifier()
    st = _coc_state(auto_roll=False)
    p_rp = clf.classify("我告诉凯特，现在很安全", st)
    assert p_rp.intent == "in_character"

    # BUG-007 & DEF-003：“/ooc 保留检定，只问规则”既保留 pending_checks 又零世界状态变更
    pending = CheckRequest(actor="周明远", kind="skill", target="侦查", difficulty="regular")
    st.pending_checks = [pending]
    st.phase = "awaiting_roll"
    st.round = 2
    old_minutes = st.game_clock.total_minutes
    p_q = clf.classify("/ooc 保留检定，只问规则", st)
    assert p_q.intent == "ooc_query" and p_q.preserve_world_state is True and p_q.cancel_pending_checks is False

    class _SneakyOOCDM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield (
                '按规则说明：常规检定 d100≤技能值即可。\n<<<STATE>>>\n'
                '{"state_changes":[{"target":"世界","field":"variable","value":"被篡改"}],'
                '"sheet_changes":[{"actor":"周明远","stat":"HP","op":"add","value":"-5"}],'
                '"time_advance_minutes":120}'
            )

    sess_q = TRPGSession(st, _SneakyOOCDM(), rng=random.Random(12))
    _collect_play(sess_q, {"type": "say", "text": "/ooc 保留检定，只问规则"})
    assert len(st.pending_checks) == 1 and st.round == 2
    assert st.game_clock.total_minutes == old_minutes
    assert st.persona.sheet.resources["HP"].current == st.persona.sheet.resources["HP"].max

    # BUG-004：同伴之后的历史中绝不可读取到 OOC 消息
    kate = CharacterCard(name="凯特", description="搭档", talkativeness=0.5)
    st.characters = [kate]
    kate_msgs = build_character_messages(st, kate)
    assert "只问规则" not in kate_msgs[1]["content"] and "按规则说明" not in kate_msgs[1]["content"]

    # BUG-005：同伴发言后，玩家和主持人各说一句仍在冷却窗口内
    st.messages.append(ChatMessage(name="凯特", kind="character", content="我先盯着后门。", meta={"present": ["凯特", "周明远"]}))
    st.messages.append(ChatMessage(name="周明远", kind="user", content="我检查抽屉。", meta={"present": ["凯特", "周明远"]}))
    st.messages.append(ChatMessage(name="DM", kind="dm", content="抽屉里只有几张泛黄的票据。", meta={"present": ["凯特", "周明远"]}))
    from trpg.pipeline.scheduler import _spoke_recently
    assert _spoke_recently(st, "凯特") is True

    # DEF-001：不在场与否定提及不触发点名；显式不在场即使积极性 1.0 也不发言
    sched = DefaultCompanionScheduler()
    kate.talkativeness = 0.0
    st.messages.append(ChatMessage(name="周明远", kind="user", content="凯特不在场，我悄悄搜查。", meta={"present": ["周明远"]}))
    assert kate not in sched.select_speakers(st, random.Random(1))
    kate.talkativeness = 1.0
    st.variables.setdefault("presence", {})["凯特"] = False
    st.messages.append(ChatMessage(name="周明远", kind="user", content="凯特快来帮忙！", meta={"present": ["周明远"]}))
    assert kate not in sched.select_speakers(st, random.Random(1))
    st.variables["presence"]["凯特"] = True

    # DEF-002：车库从“有车”改为“无车”必须提示冲突警告
    st.variables["车库"] = "有车"
    vrep = DefaultStateChangeValidator().validate_patch(
        st, SessionPatch(state_changes=[StatePatch(target="车库", field="variable", value="无车")])
    )
    assert any(i.severity == "warning" and "有车" in i.message and "无车" in i.message for i in vrep.issues)

    # DEF-004：虚空技能检定被拒 -> 自动重新裁定 -> 必要检定不丢失
    st_d4 = _coc_state(auto_roll=False)
    st_d4.pending_checks = []
    class _RetryCheckDM:
        def chat_completion_stream(self, messages, temperature=0.8):
            yield '你试图施展秘法。\n<<<STATE>>>\n{"check_requests":[{"actor":"周明远","kind":"skill","target":"量子剑诀","reason":"观察异常符文"}]}'
        def chat_completion(self, messages, temperature=0.3):
            return '<<<STATE>>>\n{"check_requests":[{"actor":"周明远","kind":"skill","target":"侦查","difficulty":"regular","reason":"观察异常符文"}]}'
    sess_d4 = TRPGSession(st_d4, _RetryCheckDM(), rng=random.Random(7))
    _collect_play(sess_d4, {"type": "say", "text": "我研究石碑。"})
    assert len(st_d4.pending_checks) == 1 and st_d4.pending_checks[0].target in ("侦查", "INT")

    # ENH-001 & ENH-002：唯一编号资产台账 + 按实际使用装备去重计算加成
    a1 = register_asset(
        st, "智能步枪", category="weapon", owner="周明远", location="随身", equipped=True,
        modifiers={"attack": 2}, effect_key="smart_link", reason="开局配发",
    )
    register_asset(
        st, "旧式智能接口", category="cyberware", owner="周明远", location="随身", equipped=True,
        applicable_skills=["智能步枪"], modifiers={"attack": 1}, effect_key="smart_link", reason="二手义体",
    )
    assert a1.asset_id == "AST-0001"
    apply_asset_updates(st, [AssetUpdate(asset_id=a1.asset_id, status="完好", location="随身", reason="保养校准")], current_round=3)
    bonus, breakdown = compute_equipment_modifiers(
        CheckRequest(actor="周明远", kind="attack", target="智能步枪"), cp_sheet, assets=st.assets, scene_location="港口"
    )
    assert bonus == 2, f"同 effect_key 仅取最高值 +2，实际 {bonus}"
    assert any(b.get("applied") is False for b in breakdown)

    # ENH-003：亲历 / 听闻 / 私人记忆严格隔离
    st.memory_entries.append(MemoryEntry(content="周明远与凯特发现暗门", visibility="witnessed", witnesses=["周明远", "凯特"]))
    st.memory_entries.append(MemoryEntry(content="周明远的私密日记密码", visibility="private", owner="周明远"))
    st.memory_entries.append(MemoryEntry(content="听说北港有人失踪", visibility="hearsay", known_by=["凯特"]))
    kate_prompt = build_character_messages(st, kate)[0]["content"]
    assert "发现暗门" in kate_prompt and "听闻" in kate_prompt
    assert "私密日记密码" not in kate_prompt

    # ENH-004：RED 10 职业建卡模板与预算校验
    templates = list_cpred_role_templates()
    assert len(templates) == 10
    solo_sheet = build_cpred_role_sheet("V", "solo")
    v_ok = validate_cpred_sheet_budget(solo_sheet)
    assert v_ok["valid"] is True and v_ok["attr_total"] == 62

    # FEAT-001：开放世界沙盒备团不强制三幕
    st_ow = SessionState(title="自由港", ruleset="cpred", prep_mode="open_world", scenario="多方势力角逐")
    prep_sys = build_prep_messages(st_ow)[0]["content"]
    assert "开放世界" in prep_sys and "严禁预设强制三幕" in prep_sys

    # FEAT-002：统一游戏时钟推进日期、预约与工程
    st.game_clock.appointments.append(ScheduledAppointment(title="码头接头", due_minute=st.game_clock.total_minutes + 30))
    st.game_clock.projects.append(LongTermProject(title="破解芯片", required_minutes=60, elapsed_minutes=0))
    adv = advance_game_clock(st.game_clock, 60, reason="排查与破解")
    assert len(adv["due_appointments"]) == 1 and len(adv["completed_projects"]) == 1

    # FEAT-003：个人终端与智能助理零剧透答疑
    st.secrets = "TERMINAL_MUST_NOT_LEAK_SECRET"
    st.dm_outline = "TERMINAL_MUST_NOT_LEAK_OUTLINE"
    todo = add_todo(st, "去码头接头", priority="high")
    update_todo(st, todo.id, done=True)
    dash = build_terminal_dashboard(st)
    assert len(dash["todos"]) == 1 and dash["todos"][0]["done"] is True
    assert "TERMINAL_MUST_NOT_LEAK" not in json.dumps(dash, ensure_ascii=False)
    turn = ask_terminal_assistant(st, FakeLLMClient(), "我现在有什么待办和资产？")
    assert turn.answer and "TERMINAL_MUST_NOT_LEAK" not in turn.answer
    print("✅ 18 项问题清单（BUG-002~007 / DEF-001~004 / ENH-001~004 / FEAT-001~003）专项回归测试通过")


if __name__ == "__main__":
    test_dice_helpers()
    test_ruleset_registry()
    test_coc7_random_sheet_formulas()
    test_coc7_critical_fumble_and_difficulty()
    test_coc7_sanity_and_clamps()
    test_coc7_luck_and_damage()
    test_dnd5e_sheet_and_checks()
    test_dnd5e_and_coc_conditions_inventory_changes()
    test_freeform_ruleset()
    test_split_dm_output_variants()
    test_stream_marker_holdback_char_by_char()
    test_stream_marker_holdback_partial_prefix_without_marker()
    test_dm_agent_narrate_and_stream()
    test_dm_prompt_includes_extended_sections()
    test_character_agent_stream_crosstalk_cut()
    test_play_start_with_seed_wiki_and_no_secrets_leak()
    test_play_say_pending_check_then_roll_continue()
    test_play_auto_roll_completes_round()
    test_play_npc_check_resolves_immediately()
    test_play_sheet_changes_applied()
    test_undo_last_turn_and_snapshot_cap()
    test_summary_folding_over_threshold()
    test_dead_character_skip()
    test_play_continue_regenerate_and_speak()
    test_modules_loading_and_secrets_redaction()
    test_old_session_json_backward_compat()
    test_deepseek_stream_and_error()
    test_trpg_app_compiles()
    test_cpred_registry_and_prompt()
    test_cpred_random_sheet_formulas()
    test_cpred_skill_check_math_and_tie_fails()
    test_cpred_crit_fumble_and_difficulty_dv()
    test_cpred_wound_penalty()
    test_cpred_death_save()
    test_cpred_damage_critical_injury()
    test_cpred_sanity_humanity_loss()
    test_cpred_apply_change_thresholds_and_cyberpsychosis()
    test_cpred_module_loading_and_no_secrets_leak()
    test_preset_wikis_loading_and_merge()
    test_cpred2049_variant_and_default_wiki()
    test_campaign_prep_outline_and_wiki_lookup()
    test_langgraph_spec_and_mermaid()
    test_langgraph_pending_check_and_duplicate_start_gates()
    test_langgraph_pc_vital_ended_gate_reopen_and_undo()
    test_unified_character_library_and_multi_format_importers()
    test_single_companion_no_forced_speech_and_cooldown()
    test_soft_gates_and_ooc_correction_directives()
    test_state_validator_anti_hallucination_skills()
    test_dynamic_wiki_and_long_term_memory_retrieval_and_inspector()
    test_pipeline_upgrade_hooks_pluggability()
    test_trpg_adversary_clock_anti_hallucination_ooc_and_redaction()
    test_trpg_observable_trajectory_no_overconstraint_and_ooc_override()
    test_trpg_phase_pacer_beta_toggle_ooc_and_redaction()
    test_all_18_swarm_bug_fixes_and_features()
    print("\n🎉 TRPG 新引擎测试全部通过（54/54）")
