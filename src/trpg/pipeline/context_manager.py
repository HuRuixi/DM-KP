"""结构化世界状态投影器、上下文管理器与上下文检查器。"""

import json
from typing import Any, Dict, List, Optional, Tuple

from ..models import ChatMessage, SessionState
from ..rules import get_ruleset
from ..world_clock import format_clock_brief
from .interfaces import (
    ContextInspectionReport,
    ContextManager,
    ContextSection,
    DynamicWikiRetriever,
    LongTermMemoryRetriever,
    ParsedPlayerInput,
    StructuredWorldView,
    WorldStateProjector,
)

STATE_MARKER = "<<<STATE>>>"
MAX_HISTORY_CHARS = 4000
DEFAULT_CONTEXT_BUDGET = 12000

DM_SYSTEM_PROMPT = """你是一位资深 TRPG 主持人（{gm_title}），主持一场桌面角色扮演游戏。
你的职责：
1. 以生动但克制的笔触叙述世界对玩家行动的回应，营造沉浸感；叙事不超过 400 字。
2. 公正裁决：尊重世界规则与角色设定，不迁就玩家；失败与代价是故事的一部分。
3. 绝不代替玩家角色做决定或发言；可以描写 NPC、环境与后果。
4. 对话历史中出现骰子或检定结果时，以其为判定依据演绎成败（大成功与大失败要有戏剧化处理）。
5. 绝不直接向玩家剧透私密设定，只能通过线索、环境与 NPC 反应侧面透露。
6. 尊重玩家的场外（OOC）修正与规则纠偏指令：若玩家指出技能不存在、判定有误、数值扣错或要求撤销/改判，必须坦诚承认并按修正指令调整后续裁决与状态补丁，绝不得死板拒绝。

【输出格式（严格遵守）】
先输出本轮旁白正文（纯中文叙述，不含 JSON），然后单独一行输出标记：
<<<STATE>>>
紧接着输出**唯一一个**合法 JSON 对象（不要用 markdown 代码块包裹），包含以下键：
{{
  "state_changes": [{{"target": "角色名/party/world", "field": "status/location/inventory/clue/variable", "value": "新值"}}],
  "sheet_changes": [{{"actor": "角色名", "stat": "HP/MP/SAN/HUM/LUCK/conditions/inventory", "op": "add|set", "value": "-1d6"}}],
  "check_requests": [{{"actor": "角色名", "kind": "skill|attribute|save|attack|sanity|luck|damage|custom", "target": "严格使用角色表或规则集标准技能/属性名", "difficulty": "regular|hard|extreme", "dc": 12, "modifier": 0, "advantage": "none|advantage|disadvantage|bonus|penalty", "dice": "1/1d6", "reason": "检定原因"}}],
  "suggested_actions": ["行动建议1", "行动建议2", "行动建议3"],
  "scene": {{"location": "地点", "time": "时间", "mood": "氛围"}},
  "adversary_updates": [{{"name": "仅限已登记幕后势力名", "progress_delta": 0, "alertness_delta": 0.0, "omen": "对外侧面征兆（不含剧透）", "reason": "变更原因"}}],
  "asset_updates": [{{"asset_id": "AST-xxxx或留空", "name": "资产名", "owner": "归属", "location": "位置", "status": "完好/受损/丢失/寄放", "equipped": true, "reason": "变更原因"}}],
  "time_advance_minutes": null,
  "wiki_notes": "需记入世界wiki的新设定或关键事件，无则留空字符串"
}}
无变更的数组留空 []（严禁在 adversary_updates 中虚空编造未登记的势力），无需更新的 scene 留空 {{}}，time_advance_minutes 不确定时填 null。"""


def _format_assets_context(state: SessionState) -> str:
    """格式化已登记的重要资产台账摘要（优先复用 assets.format_assets_brief）。"""
    if not state.assets:
        return ""
    try:
        from ..assets import format_assets_brief  # type: ignore[import-not-found]

        return str(format_assets_brief(state) or "").strip()
    except Exception:
        lines = []
        for a in state.assets[:12]:
            eq = "（已装备）" if a.equipped else ""
            lines.append(
                f"- {a.asset_id} {a.name}{eq}｜归属：{a.owner or '未登记'}｜位置：{a.location}｜状态：{a.status}"
            )
        return "\n".join(lines)


def _format_scene_text(state: SessionState) -> str:
    items = []
    if state.scene.location:
        items.append(f"地点：{state.scene.location}")
    if state.scene.time:
        items.append(f"时间：{state.scene.time}")
    if state.scene.mood:
        items.append(f"氛围：{state.scene.mood}")
    return "｜".join(items)


def _format_characters_brief(state: SessionState, exclude: str = "") -> str:
    lines = []
    status_map = state.variables.get("status", {})
    if not isinstance(status_map, dict):
        status_map = {}
    for card in state.characters:
        if card.name == exclude:
            continue
        muted_tag = "（已静音）" if card.name in state.muted else ""
        personality = f"｜性格：{card.personality}" if card.personality else ""
        status = status_map.get(card.name, "")
        if not status and card.sheet and card.sheet.conditions:
            status = "、".join(card.sheet.conditions)
        status_text = f"｜当前状态：{status}" if status else ""
        lines.append(f"- {card.name}{muted_tag}{personality}{status_text}")
    return "\n".join(lines)


def _format_history_text(
    messages: List[ChatMessage],
    max_chars: int = MAX_HISTORY_CHARS,
    gm_title: str = "DM",
) -> str:
    blocks: List[str] = []
    total = 0
    for msg in reversed(messages):
        if msg.kind == "system":
            line = f"【系统】{msg.content}"
        elif msg.kind == "dm":
            line = f"【{gm_title}】{msg.content}"
        else:
            line = f"{msg.name}：{msg.content}"
        if total + len(line) > max_chars:
            break
        blocks.append(line)
        total += len(line)
    return "\n\n".join(reversed(blocks)) if blocks else "（冒险刚刚开始）"


def _recent_messages_slice(state: SessionState) -> List[ChatMessage]:
    upto = max(0, min(state.summary_upto, len(state.messages)))
    return state.messages[upto:]


# -------------------- 默认结构化世界状态投影器 --------------------


class DefaultWorldStateProjector(WorldStateProjector):
    """把 SessionState 投影为结构化世界状态视图（含 PC 合法技能白名单）。"""

    upgrade_hint = "当前为轻量状态投影；可升级为基于知识图谱（KG）的实体关系与时空一致性视图。"

    def project(self, state: SessionState) -> StructuredWorldView:
        ruleset = get_ruleset(state.ruleset)
        pc_summary = ""
        pc_valid_skills: List[str] = []
        if state.mode == "扮演":
            if state.persona.sheet is not None:
                pc_summary = "[PC] " + ruleset.sheet_summary(state.persona.sheet)
                pc_valid_skills = ruleset.valid_skills(state.persona.sheet)
            else:
                pc_valid_skills = ruleset.valid_skills(None)

        party_summaries: List[str] = []
        for card in state.characters:
            if card.sheet is not None:
                party_summaries.append("[同伴] " + ruleset.sheet_summary(card.sheet))

        active_rules = [r.description for r in state.wiki.world_rules()] if state.wiki else []
        pending_summary = [
            f"{c.actor}:{c.target or c.kind}" for c in state.pending_checks
        ]
        # 剔除内部下划线字段以免污染模型视角
        clean_vars = {k: v for k, v in (state.variables or {}).items() if not str(k).startswith("_")}

        return StructuredWorldView(
            ruleset_id=ruleset.id,
            ruleset_name=ruleset.name,
            gm_title=ruleset.gm_title,
            phase=state.phase,
            gate_mode=state.gate_mode,
            round=state.round,
            scene_text=_format_scene_text(state),
            pc_summary=pc_summary,
            pc_valid_skills=pc_valid_skills,
            party_summaries=party_summaries,
            variables=clean_vars,
            active_rules=active_rules,
            pending_checks_summary=pending_summary,
            pacer_enabled=bool(state.pacer_enabled),
            narrative_pressure_s=state.pacer_state.effective_s,
            narrative_regime=state.pacer_state.regime,
            narrative_regime_label=state.pacer_state.to_public_dict(enabled=state.pacer_enabled)["regime_label"],
        )


# -------------------- 默认上下文管理器与检查器 --------------------


class DefaultContextManager(ContextManager):
    """汇聚五路输入、执行优先级预算裁剪并输出健康检查报告。"""

    upgrade_hint = "当前为字符预算+规则健康检查；可升级为精确 tokenizer 预算与 LLM 冲突消解器。"

    def __init__(
        self,
        world_projector: WorldStateProjector,
        wiki_retriever: DynamicWikiRetriever,
        memory_retriever: LongTermMemoryRetriever,
        budget_chars: int = DEFAULT_CONTEXT_BUDGET,
        adversary_engine: Any = None,
        trajectory_observer: Any = None,
        phase_pacer: Any = None,
    ):
        self.world_projector = world_projector
        self.wiki_retriever = wiki_retriever
        self.memory_retriever = memory_retriever
        self.budget_chars = budget_chars
        self.adversary_engine = adversary_engine
        self.trajectory_observer = trajectory_observer
        self.phase_pacer = phase_pacer

    def _build_prepared_wiki_block(
        self,
        state: SessionState,
        already_titles: set,
        max_chars: int = 1100,
    ) -> str:
        """补充备团重点查阅档案中未被动态检索覆盖的页面，避免重复注入。"""
        if state.wiki is None or not state.prepared_wiki_pages:
            return ""
        blocks: List[str] = []
        total = 0
        for name in state.prepared_wiki_pages:
            if name in already_titles:
                continue
            page = state.wiki.get_page(name) or state.wiki.find_by_title(name)
            if page is None or page.title in already_titles:
                continue
            already_titles.add(page.title)
            snippet = (page.content or "").strip()
            if len(snippet) > 320:
                snippet = snippet[:320] + "……"
            block = f"### [{page.category}] {page.title}\n{snippet}"
            if blocks and total + len(block) > max_chars:
                break
            blocks.append(block)
            total += len(block)
        return "\n\n".join(blocks)

    def _run_health_checks(
        self,
        state: SessionState,
        world_view: StructuredWorldView,
        trimmed: List[str],
        total_chars: int,
    ) -> List[str]:
        warnings: List[str] = []
        ruleset = get_ruleset(state.ruleset)

        # 1. variables.status 与 sheet.conditions 冲突检测
        status_map = state.variables.get("status", {})
        if isinstance(status_map, dict):
            pc_name = state.persona.name.strip()
            if pc_name and state.persona.sheet is not None:
                v_dead = "死亡" in str(status_map.get(pc_name, ""))
                c_dead = any("死亡" in c for c in state.persona.sheet.conditions)
                if v_dead != c_dead:
                    warnings.append(f"状态不一致：主角「{pc_name}」在世界变量与角色表状态中的死亡标记不一致。")
            for card in state.characters:
                if card.sheet is None:
                    continue
                v_dead = "死亡" in str(status_map.get(card.name, ""))
                c_dead = any("死亡" in c for c in card.sheet.conditions)
                if v_dead != c_dead:
                    warnings.append(f"状态不一致：同伴「{card.name}」在世界变量与角色表状态中的死亡标记不一致。")

        # 2. 待检定技能合法性检测
        if not ruleset.is_open_skill_system():
            for req in state.pending_checks:
                if req.kind == "skill" and req.target:
                    sheet = state.persona.sheet if req.actor == state.persona.name else None
                    canon, _ = ruleset.resolve_canonical_skill(req.target, sheet)
                    if canon is None:
                        warnings.append(f"待检定异常：「{req.actor}」的技能「{req.target}」不在规则集可用列表中。")

        # 3. 角色表缺失提示
        if state.ruleset != "freeform" and state.mode == "扮演" and state.persona.sheet is None:
            warnings.append(f"当前为 {ruleset.name} 规则集，但主角「{state.persona.name}」尚未挂载角色数值表。")

        # 4. Wiki 缺失提示
        if state.wiki is None or not state.wiki.pages:
            warnings.append("当前会话尚未加载世界 Wiki，动态检索未召回设定条目。")

        # 5. 上下文预算预警
        if trimmed:
            warnings.append(f"上下文超出预算（{self.budget_chars} 字），已自动裁剪低优先级段落：{'、'.join(trimmed)}。")
        elif total_chars > int(self.budget_chars * 0.85):
            warnings.append(f"上下文接近预算上限（{total_chars}/{self.budget_chars} 字）。")

        return warnings

    def build_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Tuple[List[dict], ContextInspectionReport]:
        ruleset = get_ruleset(state.ruleset)
        world_view = self.world_projector.project(state)
        query_text = parsed_input.clean_text if parsed_input else ""
        if not query_text:
            non_sys = [m.content for m in state.messages[-4:] if m.kind != "system" and m.content.strip()]
            query_text = non_sys[-1] if non_sys else ""

        # 五路召回
        wiki_hits = self.wiki_retriever.retrieve(state, query=query_text, top_k=4, max_chars=1600)
        memory_hits = self.memory_retriever.retrieve(state, query=query_text, top_k=5, max_chars=900)
        recent_msgs = _recent_messages_slice(state)
        intent = parsed_input.intent if parsed_input else "in_character"

        sections: List[ContextSection] = []

        def _add_sec(
            key: str,
            title: str,
            content: str,
            priority: int,
            role: str = "system",
            redacted: bool = False,
            source: str = "",
        ) -> None:
            cleaned = (content or "").strip()
            if not cleaned:
                return
            sections.append(
                ContextSection(
                    key=key,
                    title=title,
                    role=role,  # type: ignore[arg-type]
                    content=cleaned,
                    chars=len(cleaned),
                    priority=priority,
                    redacted=redacted,
                    source=source,
                )
            )

        # P100：主持人主提示与规则要点（含标准技能词表）
        sys_core = (
            DM_SYSTEM_PROMPT.format(gm_title=ruleset.gm_title)
            + f"\n\n【规则要点】\n{ruleset.prompt_rules()}"
        )
        _add_sec("system_rules", "主持人协议与规则", sys_core, priority=100, source="ruleset")

        # P95：玩家 OOC / 修正指令 / 只读咨询最高优先级提醒
        is_readonly_query = parsed_input is not None and (
            intent == "ooc_query" or parsed_input.preserve_world_state
        )
        if is_readonly_query and parsed_input is not None:
            query_lines = [
                f"玩家本轮发起的是只读场外（OOC）规则或状态咨询：{parsed_input.clean_text}",
                f"请以 {ruleset.gm_title} 身份简明准确地回答玩家的规则/状态/检定疑问，绝不剧透私密设定，也不推进剧情。",
                "【强制约束】<<<STATE>>> 后所有状态变更数组（state_changes / sheet_changes / check_requests / "
                "adversary_updates / asset_updates）必须全部留空 []，scene 留空 {}，wiki_notes 留空 \"\"，"
                "time_advance_minutes 设为 null。",
            ]
            _add_sec("ooc_correction", "玩家规则/状态咨询（只读 OOC）", "\n".join(query_lines), priority=95, source="input_classifier")
        elif parsed_input is not None and intent in ("correction", "ooc"):
            note_lines = [
                f"玩家本轮发送了场外/修正指令：{parsed_input.clean_text}",
                "请优先核对角色表、可用技能清单与玩家诉求，诚实纠偏并给出顺畅的后续裁决；"
                "若先前误造了不存在的技能或扣错数值，请通过 state_changes / sheet_changes / check_requests 予以修正。",
            ]
            if parsed_input.cancel_pending_checks:
                note_lines.append("（系统已按修正意图暂缓/清空先前存在争议的待结算检定。）")
            _add_sec("ooc_correction", "玩家修正/OOC 指令", "\n".join(note_lines), priority=95, source="input_classifier")

        # P90：结构化世界状态（当前场景 / 统一时钟 / 玩家角色 / 角色表含完整技能 / 资产 / 变量 / 硬规则）
        state_blocks: List[str] = []
        if world_view.scene_text:
            state_blocks.append(f"【当前场景】\n{world_view.scene_text}")
        if state.game_clock is not None:
            clock_brief = format_clock_brief(state.game_clock)
            if clock_brief:
                state_blocks.append(f"【统一游戏时钟】\n{clock_brief}")
        if state.mode == "扮演" and (state.persona.description.strip() or state.persona.name):
            pc_desc = state.persona.description.strip() or "（无详细背景）"
            state_blocks.append(f"【玩家角色 {state.persona.name}】\n{pc_desc}")
        sheets_lines = ([world_view.pc_summary] if world_view.pc_summary else []) + world_view.party_summaries
        if sheets_lines:
            state_blocks.append("【角色表】\n" + "\n".join(sheets_lines))
        assets_brief = _format_assets_context(state)
        if assets_brief:
            state_blocks.append(f"【重要资产台账】\n{assets_brief}")
        if world_view.variables:
            state_blocks.append(f"【游戏变量】\n{json.dumps(world_view.variables, ensure_ascii=False)}")
        if world_view.active_rules:
            state_blocks.append(
                "【世界规则（不可违背）】\n" + "\n".join(f"- {r}" for r in world_view.active_rules)
            )
        if state_blocks:
            _add_sec("world_state", "结构化世界状态", "\n\n".join(state_blocks), priority=90, source="world_projector")

        # P85：主持人幕后私密设定、隐式大纲与反派耦合时钟（发送给 LLM，但在报告中严格脱敏！）
        secret_blocks: List[str] = []
        if state.dm_outline.strip():
            if getattr(state, "prep_mode", "structured") == "open_world":
                outline_label = "【开放世界局势与势力简报（非强制三幕剧本，按局势自由演进）】"
            else:
                outline_label = f"【{ruleset.gm_title} 隐式故事大纲（幕后节奏指南，绝不直接向玩家剧透）】"
            secret_blocks.append(f"{outline_label}\n{state.dm_outline.strip()}")
        if state.secrets.strip():
            secret_blocks.append(
                f"【{ruleset.gm_title} 私密设定（绝不直接向玩家剧透）】\n{state.secrets.strip()}"
            )
        if self.adversary_engine is not None:
            adv_ctx = self.adversary_engine.format_gm_context(state)
            if adv_ctx:
                secret_blocks.append(adv_ctx)
        if secret_blocks:
            _add_sec(
                "gm_secrets",
                "主持人幕后大纲、私密设定与暗流时钟",
                "\n\n".join(secret_blocks),
                priority=85,
                redacted=True,
                source="session_private",
            )

        # P70：世界 Wiki 动态检索结果 + 去重后的备团重点查阅档案
        retrieved_titles: List[str] = []
        wiki_blocks: List[str] = []
        if wiki_hits:
            for item in wiki_hits:
                retrieved_titles.append(item.title)
                wiki_blocks.append(
                    f"### [{item.category}] {item.title}（{item.reason}）\n{item.content}"
                )
        prep_extra = self._build_prepared_wiki_block(state, set(retrieved_titles))
        if wiki_blocks:
            wiki_header = (
                "【世界 Wiki 动态检索（按当前场景与行动召回；已覆盖备团重点查阅档案）】"
                if (state.prepared_wiki_pages and not prep_extra)
                else "【世界 Wiki 动态检索（按当前场景与行动召回）】"
            )
            _add_sec(
                "wiki_dynamic",
                "世界 Wiki 动态检索",
                wiki_header + "\n" + "\n\n".join(wiki_blocks),
                priority=70,
                source="wiki_retriever",
            )
        if prep_extra:
            _add_sec(
                "wiki_prepared",
                "备团重点查阅档案",
                f"【备团重点查阅档案（世界观与法则基准）】\n{prep_extra}",
                priority=72,
                source="campaign_prep",
            )

        # P65：长期记忆检索 + 滚动剧情摘要
        mem_blocks: List[str] = []
        if state.summary.strip():
            mem_blocks.append(f"【剧情摘要（前情提要）】\n{state.summary.strip()}")
        if memory_hits:
            mem_lines = [f"- [{m.kind}] {m.content}" for m in memory_hits]
            mem_blocks.append("【长期记忆检索（关联历史事实与线索）】\n" + "\n".join(mem_lines))
        if mem_blocks:
            _add_sec(
                "long_term_memory",
                "长期记忆与剧情摘要",
                "\n\n".join(mem_blocks),
                priority=65,
                source="memory_retriever",
            )

        # P62：低维可观测量延迟状态轨迹（仅作惯性观测，OOC/转向自动静默，低于世界状态与修正指令）
        if self.trajectory_observer is not None:
            traj_ctx = self.trajectory_observer.format_dm_context(state, parsed_input=parsed_input)
            if traj_ctx:
                _add_sec(
                    "observable_trajectory",
                    "低维状态延迟轨迹",
                    traj_ctx,
                    priority=62,
                    source="trajectory_observer",
                )

        # P61：叙事压力 s 相变节拍器（测试特性 Beta，软性参考，可全局/单局随时关闭）
        if self.phase_pacer is not None:
            pacer_ctx = self.phase_pacer.format_dm_context(state, parsed_input=parsed_input)
            if pacer_ctx:
                _add_sec(
                    "phase_pacer",
                    "相变节拍器（测试特性）",
                    pacer_ctx,
                    priority=61,
                    source="phase_pacer",
                )

        # P60：战役背景与出场角色速览
        bg_blocks: List[str] = []
        if state.scenario.strip():
            bg_blocks.append(f"【战役场景】\n{state.scenario.strip()}")
        brief = _format_characters_brief(state)
        if brief:
            bg_blocks.append(f"【出场角色】\n{brief}")
        if bg_blocks:
            _add_sec("campaign_bg", "战役背景与出场角色", "\n\n".join(bg_blocks), priority=60, source="session_state")

        # P80：近期完整消息 + 史后指令（user role）
        history_str = _format_history_text(recent_msgs, gm_title=ruleset.gm_title)
        extra_hints: List[str] = []
        if world_view.pending_checks_summary:
            extra_hints.append("当前仍有待结算检定：" + "；".join(world_view.pending_checks_summary))
        hint_text = ("\n" + "\n".join(extra_hints)) if extra_hints else ""
        if is_readonly_query:
            post_instr = (
                f"【史后指令】这是玩家的只读场外咨询（OOC Query）。请先以 {ruleset.gm_title} 身份简要准确回答疑问"
                f"（不推进剧情、不剧透），再另起一行输出 {STATE_MARKER} 和所有数组全部为空 []、scene 为 {{}}、time_advance_minutes 为 null 的 JSON 对象。"
            )
        elif intent in ("correction", "ooc"):
            post_instr = (
                f"【史后指令】这是玩家的场外修正/OOC 指令。请先以 {ruleset.gm_title} 身份简要回应并确认修正，"
                f"再另起一行输出 {STATE_MARKER} 和必要的 JSON 补丁；"
                "无变更则留空数组，不要强迫玩家绕回错误的旧检定。"
            )
        else:
            post_instr = (
                f"【史后指令】先以 {ruleset.gm_title} 口吻叙述本轮旁白（不超过 400 字），"
                f"再另起一行输出 {STATE_MARKER} 和唯一一个 JSON 补丁对象；"
                "无状态变更则 state_changes/sheet_changes 留空，无需记录则 wiki_notes 留空，"
                "发起技能检定时 target 必须来自合法技能清单，提供 2-4 条 suggested_actions 供玩家参考。"
            )
        user_content = f"{history_str}{hint_text}\n\n{post_instr}"
        _add_sec("recent_history", "近期完整消息与史后指令", user_content, priority=80, role="user", source="history")

        # -------------------- 预算裁剪 --------------------
        total_chars = sum(s.chars for s in sections)
        trimmed: List[str] = []
        if total_chars > self.budget_chars:
            # 仅裁剪可压缩的低优先级段落（绝不裁掉 P100 规则、P95 修正指令与 P80 最近消息）
            trimmable = sorted(
                [s for s in sections if s.priority < 80],
                key=lambda s: s.priority,
            )
            for sec in trimmable:
                if total_chars <= self.budget_chars:
                    break
                excess = total_chars - self.budget_chars
                keep = max(120, sec.chars - excess)
                if keep < sec.chars:
                    sec.content = sec.content[:keep].rstrip() + "……"
                    saved = sec.chars - len(sec.content)
                    sec.chars = len(sec.content)
                    sec.truncated = True
                    total_chars -= saved
                    trimmed.append(sec.title)

        # 按固定阅读顺序组装 system 与 user 消息
        sys_order = [
            "system_rules",
            "wiki_dynamic",
            "wiki_prepared",
            "campaign_bg",
            "long_term_memory",
            "observable_trajectory",
            "phase_pacer",
            "gm_secrets",
            "world_state",
            "ooc_correction",
        ]
        sec_map = {s.key: s for s in sections}
        sys_parts = [sec_map[k].content for k in sys_order if k in sec_map]
        user_final = sec_map["recent_history"].content if "recent_history" in sec_map else ""

        messages = [
            {"role": "system", "content": "\n\n".join(sys_parts)},
            {"role": "user", "content": user_final},
        ]

        warnings = self._run_health_checks(state, world_view, trimmed, total_chars)
        # 粗估中文 token（约 1.5 字符 / token）
        est_tokens = max(1, int(round(total_chars / 1.5)))
        report = ContextInspectionReport(
            total_chars=total_chars,
            estimated_tokens=est_tokens,
            budget_chars=self.budget_chars,
            sections=sections,
            warnings=warnings,
            retrieved_wiki_titles=retrieved_titles,
            retrieved_memory_count=len(memory_hits),
            recent_message_count=len(recent_msgs),
            intent=intent,
            trimmed_sections=trimmed,
        )
        # 返回前生成完全脱敏的报告副本，避免调用方误泄露
        safe_report = ContextInspectionReport(**report.to_public_dict())
        return messages, safe_report

    def inspect(self, state: SessionState, query: str = "") -> ContextInspectionReport:
        parsed = ParsedPlayerInput(raw_text=query, clean_text=query, intent="in_character") if query else None
        _, report = self.build_dm_context(state, parsed_input=parsed)
        return report
