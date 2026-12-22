"""基于 LangGraph 的跑团交互状态图：显式节点、四重门禁（Gates）与条件路由（Routers）。

图拓扑概览：
START -> entry_gate --(拦截)--> finalize -> END
                    --(start)--> campaign_prep -> opening_companions -> dm_narrate
                    --(say)----> record_user_action -----------------> dm_narrate
                    --(continue)-> snapshot_continue -----------------> dm_narrate
                    --(roll)---> resolve_pending_checks --(未清完)---> finalize
                                                        --(已清完)---> dm_followup
                    --(speak)--> manual_speak -----------------------> finalize
                    --(regenerate)-> regenerate_last ----------------> finalize
                    --(reopen)-> reopen_session ---------------------> finalize

dm_narrate -> check_dispatch_gate --(玩家检定挂起)--> finalize
                                  --(立即结算检定)--> dm_followup -> pc_vital_gate
                                  --(无检定)------------------------> pc_vital_gate

pc_vital_gate --(PC 终局失能/阵亡)--> end_round(非start) / finalize(start)
              --(start 开场完毕)----> finalize
              --(常规推进)----------> companion_schedule_gate --(有同伴)--> companions_act -> end_round -> finalize
                                                              --(无同伴)---------------------> end_round -> finalize
"""

from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from .models import CharacterCard, ChatMessage, CheckRequest, SessionPatch
from .prompts import _substitute

if TYPE_CHECKING:
    from .session import TRPGSession


VALID_TURN_ACTIONS = ("start", "say", "continue", "roll", "speak", "regenerate", "reopen")

# 触发玩家主角终局门禁的状态关键词
PC_TERMINAL_CONDITIONS = ("死亡", "永久疯狂", "赛博精神病")


class TurnGraphState(TypedDict, total=False):
    """单次交互回合在 LangGraph 中流转的状态上下文。"""

    action: Dict[str, Any]
    act_type: str
    gate_passed: bool
    gate_code: str
    gate_reason: str
    patch: Optional[SessionPatch]
    immediate_checks: List[CheckRequest]
    deferred_checks: List[CheckRequest]
    roll_targets: List[CheckRequest]
    scheduled_companions: List[CharacterCard]
    pc_fallen: bool
    pc_fallen_reason: str
    skip_state_event: bool
    trace: List[str]


def _emit(event: Dict[str, Any]) -> None:
    """向 LangGraph custom stream 写入单条实时 SSE 事件。"""
    writer = get_stream_writer()
    writer(event)


def _detect_pc_terminal_reason(session: "TRPGSession") -> str:
    """检查玩家主角是否处于死亡/永久失能状态，返回原因描述（未触发返回空串）。"""
    state = session.state
    if state.mode != "扮演":
        return ""
    pc_name = state.persona.name.strip()
    status_map = state.variables.get("status", {})
    if isinstance(status_map, dict) and pc_name:
        raw_status = str(status_map.get(pc_name, ""))
        for term in PC_TERMINAL_CONDITIONS:
            if term in raw_status:
                return f"主角「{pc_name}」状态变为「{raw_status}」"
    if state.persona.sheet is not None:
        for cond in state.persona.sheet.conditions:
            for term in PC_TERMINAL_CONDITIONS:
                if term in cond:
                    return f"主角「{pc_name or state.persona.sheet.name}」陷入「{cond}」"
    return ""


def sync_session_phase(session: "TRPGSession") -> None:
    """根据会话数据对齐 phase 门禁状态（兼容旧存档加载与外部变更）。"""
    state = session.state
    if state.phase == "ended":
        return
    if state.pending_checks:
        state.phase = "awaiting_roll"
    else:
        state.phase = "idle"


def build_trpg_turn_graph(session: "TRPGSession"):
    """为指定 TRPGSession 构建并编译带门禁与条件路由的 LangGraph 状态图。"""

    # -------------------- 门禁 1：入口合法性与阶段锁门禁 --------------------
    def entry_gate(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["entry_gate"]
        action = gstate.get("action") or {}
        act_type = str(action.get("type", "")).strip().lower()
        state = session.state
        sync_session_phase(session)

        def _reject(code: str, reason: str, emit_state: bool = True) -> Dict[str, Any]:
            _emit(
                {
                    "type": "gate_blocked",
                    "code": code,
                    "action": act_type,
                    "phase": state.phase,
                    "message": reason,
                }
            )
            _emit({"type": "error", "message": reason})
            return {
                "act_type": act_type,
                "gate_passed": False,
                "gate_code": code,
                "gate_reason": reason,
                "skip_state_event": not emit_state,
                "trace": trace,
            }

        if act_type not in VALID_TURN_ACTIONS:
            return _reject("unknown_action", f"未知动作类型：{act_type!r}", emit_state=False)

        # 允许显式解除终局门禁以便继续后日谈或调整
        if act_type == "reopen":
            return {
                "act_type": act_type,
                "gate_passed": True,
                "gate_code": "ok",
                "gate_reason": "",
                "trace": trace,
            }

        # 终局门禁：战役已终局时禁止推进（仅允许外部 undo 或 reopen）
        if state.phase == "ended":
            reason = state.ended_reason or "战役已进入终局"
            return _reject(
                "session_ended",
                f"门禁拦截：{reason}。请使用「撤销」回退或发送 reopen 解除终局锁定。",
            )

        # 待检定挂起门禁：存在未掷骰检定时，严禁绕过检定执行其他动作
        if state.pending_checks and act_type != "roll":
            names = "、".join(f"{c.actor}({c.target or c.kind})" for c in state.pending_checks)
            return _reject(
                "pending_checks_locked",
                f"门禁拦截：当前存在待结算检定【{names}】，请先完成掷骰（roll）后再继续行动。",
            )

        # 空检定门禁：无待检定时拒绝 roll
        if act_type == "roll":
            check_ids = action.get("check_ids")
            if check_ids:
                wanted = set(check_ids)
                targets = [c for c in state.pending_checks if c.id in wanted]
            else:
                targets = list(state.pending_checks)
            if not targets:
                return _reject("no_pending_checks", "当前没有待结算的检定")
            return {
                "act_type": act_type,
                "gate_passed": True,
                "gate_code": "ok",
                "gate_reason": "",
                "roll_targets": targets,
                "trace": trace,
            }

        # 重复开团门禁：防止已开始的存档被重复执行 start
        if act_type == "start":
            if (state.round > 0 or len(state.messages) > 0) and not bool(action.get("force", False)):
                return _reject(
                    "already_started",
                    "门禁拦截：当前战役已经开团，不能重复执行开场（如需强制重开请传 force=true）。",
                )

        # 玩家输入与主角生死门禁
        if act_type == "say":
            text = str(action.get("text", "")).strip()
            if not text:
                return _reject("empty_input", "行动内容不能为空", emit_state=False)
            terminal = _detect_pc_terminal_reason(session)
            if terminal:
                state.phase = "ended"
                state.ended_reason = terminal
                return _reject("pc_dead", f"门禁拦截：{terminal}，无法继续扮演行动。")

        # 指定角色发言门禁：角色存在性与生死检查
        if act_type == "speak":
            char_name = str(action.get("character", "")).strip()
            card = session._find_card(char_name)
            if card is None:
                return _reject("character_not_found", f"未找到角色：{char_name}")
            if session._is_dead(card):
                return _reject("character_dead", f"角色「{char_name}」已死亡，无法发言")

        return {
            "act_type": act_type,
            "gate_passed": True,
            "gate_code": "ok",
            "gate_reason": "",
            "trace": trace,
        }

    # -------------------- 入口路由器 --------------------
    def route_after_entry_gate(gstate: TurnGraphState) -> str:
        if not gstate.get("gate_passed", False):
            return "finalize"
        act_type = gstate.get("act_type", "")
        mapping = {
            "start": "campaign_prep",
            "say": "record_user_action",
            "continue": "snapshot_continue",
            "roll": "resolve_pending_checks",
            "speak": "manual_speak",
            "regenerate": "regenerate_last",
            "reopen": "reopen_session",
        }
        return mapping.get(act_type, "finalize")

    # -------------------- 动作前置节点 --------------------
    def reopen_session(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["reopen_session"]
        session.state.ended_reason = ""
        session.state.phase = "awaiting_roll" if session.state.pending_checks else "idle"
        msg = session.add_system_note("已解除终局门禁锁定，战役继续。")
        _emit({"type": "message", "message": msg.model_dump()})
        return {"trace": trace}

    def campaign_prep(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["campaign_prep"]
        session._save_snapshot()
        action = gstate.get("action") or {}
        seed_wiki = bool(action.get("seed_wiki", False))
        for ev in session._prepare_campaign(seed_wiki=seed_wiki):
            _emit(ev)
        return {"trace": trace}

    def opening_companions(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["opening_companions"]
        user_name = session.state.persona.name
        for card in session.state.characters:
            if card.first_mes.strip():
                content = _substitute(card.first_mes.strip(), card.name, user_name)
                msg = session._append(card.name, "character", content)
                _emit({"type": "message", "message": msg.model_dump()})
        return {"trace": trace}

    def record_user_action(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["record_user_action"]
        session._save_snapshot()
        text = str((gstate.get("action") or {}).get("text", "")).strip()
        speaker = session.state.persona.name if session.state.mode == "扮演" else "导演"
        user_msg = session._append(speaker, "user", text)
        _emit({"type": "message", "message": user_msg.model_dump()})
        return {"trace": trace}

    def snapshot_continue(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["snapshot_continue"]
        session._save_snapshot()
        return {"trace": trace}

    # -------------------- DM 叙事与检定门禁分流 --------------------
    def dm_narrate(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["dm_narrate"]
        patch: Optional[SessionPatch] = None
        gen = session._stream_dm_turn()
        while True:
            try:
                _emit(next(gen))
            except StopIteration as stop:
                patch = stop.value
                break
        return {"patch": patch, "trace": trace}

    def check_dispatch_gate(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["check_dispatch_gate"]
        patch = gstate.get("patch")
        reqs = list(patch.check_requests) if (patch is not None and patch.check_requests) else []
        if not reqs:
            session.state.phase = "idle"
            return {"immediate_checks": [], "deferred_checks": [], "trace": trace}

        immediate: List[CheckRequest] = []
        deferred: List[CheckRequest] = []
        for req in reqs:
            if not (req.actor or "").strip():
                continue
            if session._is_pc_actor(req.actor) and not session.state.auto_roll:
                deferred.append(req)
            else:
                immediate.append(req)

        for req in immediate:
            result, sys_msg = session._resolve_check(req)
            _emit({"type": "check_result", "result": result.model_dump()})
            _emit({"type": "message", "message": sys_msg.model_dump()})

        if deferred:
            session.state.pending_checks.extend(deferred)
            session.state.phase = "awaiting_roll"
            _emit({"type": "check_required", "checks": [c.model_dump() for c in deferred]})
        else:
            session.state.phase = "idle"

        return {
            "immediate_checks": immediate,
            "deferred_checks": deferred,
            "trace": trace,
        }

    def route_after_check_dispatch(gstate: TurnGraphState) -> str:
        if gstate.get("deferred_checks"):
            return "finalize"
        if gstate.get("immediate_checks"):
            return "dm_followup"
        return "pc_vital_gate"

    # -------------------- 玩家手动掷骰结算与后续演绎 --------------------
    def resolve_pending_checks(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["resolve_pending_checks"]
        targets = list(gstate.get("roll_targets") or [])
        session._save_snapshot()
        resolved_ids = {c.id for c in targets}
        session.state.pending_checks = [
            c for c in session.state.pending_checks if c.id not in resolved_ids
        ]
        for req in targets:
            result, sys_msg = session._resolve_check(req)
            _emit({"type": "check_result", "result": result.model_dump()})
            _emit({"type": "message", "message": sys_msg.model_dump()})

        session.state.phase = "awaiting_roll" if session.state.pending_checks else "idle"
        return {"trace": trace}

    def route_after_roll(gstate: TurnGraphState) -> str:
        if session.state.pending_checks:
            return "finalize"
        return "dm_followup"

    def dm_followup(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["dm_followup"]
        gen = session._stream_dm_turn()
        while True:
            try:
                _emit(next(gen))
            except StopIteration:
                break
        return {"trace": trace}

    # -------------------- 门禁 3：主角生死/心智终局门禁 --------------------
    def pc_vital_gate(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["pc_vital_gate"]
        reason = _detect_pc_terminal_reason(session)
        if reason:
            session.state.phase = "ended"
            session.state.ended_reason = reason
            note = session.add_system_note(f"终局通告｜{reason}，本场冒险进入终局阶段。")
            _emit({"type": "message", "message": note.model_dump()})
            return {"pc_fallen": True, "pc_fallen_reason": reason, "trace": trace}
        return {"pc_fallen": False, "pc_fallen_reason": "", "trace": trace}

    def route_after_vital_gate(gstate: TurnGraphState) -> str:
        act_type = gstate.get("act_type", "")
        if gstate.get("pc_fallen"):
            return "finalize" if act_type == "start" else "end_round"
        if act_type == "start":
            return "finalize"
        return "companion_schedule_gate"

    # -------------------- 门禁 4：同伴调度门禁与同伴扮演 --------------------
    def companion_schedule_gate(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["companion_schedule_gate"]
        speakers = session._schedule()
        return {"scheduled_companions": speakers, "trace": trace}

    def route_after_companion_gate(gstate: TurnGraphState) -> str:
        if gstate.get("scheduled_companions"):
            return "companions_act"
        return "end_round"

    def companions_act(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["companions_act"]
        for card in gstate.get("scheduled_companions") or []:
            for ev in session._stream_single_character(card):
                _emit(ev)
        return {"trace": trace}

    # -------------------- 单角色点名 / 重生成 / 回合收尾 --------------------
    def manual_speak(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["manual_speak"]
        char_name = str((gstate.get("action") or {}).get("character", "")).strip()
        card = session._find_card(char_name)
        if card is not None:
            for ev in session._stream_single_character(card):
                _emit(ev)
        return {"trace": trace}

    def regenerate_last(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["regenerate_last"]
        if not session.state.messages:
            return {"trace": trace}
        last = session.state.messages[-1]
        if last.kind == "dm":
            session._save_snapshot()
            session.state.messages.pop()
            gen = session._stream_dm_turn()
            while True:
                try:
                    _emit(next(gen))
                except StopIteration:
                    break
        elif last.kind == "character":
            card = session._find_card(last.name)
            if card is not None:
                session._save_snapshot()
                session.state.messages.pop()
                for ev in session._stream_single_character(card):
                    _emit(ev)
        return {"trace": trace}

    def end_round(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["end_round"]
        for ev in session._end_round_events():
            _emit(ev)
        return {"trace": trace}

    def finalize(gstate: TurnGraphState) -> Dict[str, Any]:
        trace = list(gstate.get("trace", [])) + ["finalize"]
        session.state.last_graph_trace = trace
        sync_session_phase(session)
        if not gstate.get("skip_state_event", False):
            _emit(session._event_state())
        _emit({"type": "done"})
        return {"trace": trace}

    # -------------------- 组装 LangGraph StateGraph --------------------
    workflow = StateGraph(TurnGraphState)

    workflow.add_node("entry_gate", entry_gate)
    workflow.add_node("reopen_session", reopen_session)
    workflow.add_node("campaign_prep", campaign_prep)
    workflow.add_node("opening_companions", opening_companions)
    workflow.add_node("record_user_action", record_user_action)
    workflow.add_node("snapshot_continue", snapshot_continue)
    workflow.add_node("dm_narrate", dm_narrate)
    workflow.add_node("check_dispatch_gate", check_dispatch_gate)
    workflow.add_node("resolve_pending_checks", resolve_pending_checks)
    workflow.add_node("dm_followup", dm_followup)
    workflow.add_node("pc_vital_gate", pc_vital_gate)
    workflow.add_node("companion_schedule_gate", companion_schedule_gate)
    workflow.add_node("companions_act", companions_act)
    workflow.add_node("manual_speak", manual_speak)
    workflow.add_node("regenerate_last", regenerate_last)
    workflow.add_node("end_round", end_round)
    workflow.add_node("finalize", finalize)

    workflow.add_edge(START, "entry_gate")
    workflow.add_conditional_edges(
        "entry_gate",
        route_after_entry_gate,
        {
            "campaign_prep": "campaign_prep",
            "record_user_action": "record_user_action",
            "snapshot_continue": "snapshot_continue",
            "resolve_pending_checks": "resolve_pending_checks",
            "manual_speak": "manual_speak",
            "regenerate_last": "regenerate_last",
            "reopen_session": "reopen_session",
            "finalize": "finalize",
        },
    )

    workflow.add_edge("campaign_prep", "opening_companions")
    workflow.add_edge("opening_companions", "dm_narrate")
    workflow.add_edge("record_user_action", "dm_narrate")
    workflow.add_edge("snapshot_continue", "dm_narrate")
    workflow.add_edge("dm_narrate", "check_dispatch_gate")

    workflow.add_conditional_edges(
        "check_dispatch_gate",
        route_after_check_dispatch,
        {
            "finalize": "finalize",
            "dm_followup": "dm_followup",
            "pc_vital_gate": "pc_vital_gate",
        },
    )

    workflow.add_conditional_edges(
        "resolve_pending_checks",
        route_after_roll,
        {
            "finalize": "finalize",
            "dm_followup": "dm_followup",
        },
    )

    workflow.add_edge("dm_followup", "pc_vital_gate")

    workflow.add_conditional_edges(
        "pc_vital_gate",
        route_after_vital_gate,
        {
            "finalize": "finalize",
            "end_round": "end_round",
            "companion_schedule_gate": "companion_schedule_gate",
        },
    )

    workflow.add_conditional_edges(
        "companion_schedule_gate",
        route_after_companion_gate,
        {
            "companions_act": "companions_act",
            "end_round": "end_round",
        },
    )

    workflow.add_edge("companions_act", "end_round")
    workflow.add_edge("end_round", "finalize")
    workflow.add_edge("manual_speak", "finalize")
    workflow.add_edge("regenerate_last", "finalize")
    workflow.add_edge("reopen_session", "finalize")
    workflow.add_edge("finalize", END)

    return workflow.compile()


def run_trpg_turn(session: "TRPGSession", action: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    """通过编译后的 LangGraph 状态图执行单次跑团交互，实时流式产出 SSE 事件。"""
    compiled = session._turn_graph
    for event in compiled.stream({"action": action or {}, "trace": []}, stream_mode="custom"):
        yield event


def get_trpg_graph_spec(session: Optional["TRPGSession"] = None) -> Dict[str, Any]:
    """导出 LangGraph 跑团状态图结构元数据与 Mermaid 图，供调试、测试与前端可视化。"""
    if session is None:
        from .fake_llm import FakeLLMClient
        from .models import SessionState
        from .session import TRPGSession

        session = TRPGSession(SessionState(), FakeLLMClient())

    compiled = session._turn_graph
    drawable = compiled.get_graph()
    mermaid = drawable.draw_mermaid()
    nodes = [n for n in drawable.nodes.keys() if n not in ("__start__", "__end__")]
    edges = [
        {"source": e.source, "target": e.target, "conditional": bool(e.conditional)}
        for e in drawable.edges
    ]
    gates = [
        {
            "node": "entry_gate",
            "name": "入口合法性与阶段锁门禁",
            "rules": [
                "校验动作类型（start/say/continue/roll/speak/regenerate/reopen）",
                "终局门禁（phase=='ended' 时阻止推进，仅允许 undo 或 reopen）",
                "待检定挂起门禁（pending_checks 非空时强制锁定为 roll，拒绝绕过检定）",
                "空检定门禁（无待检定时拒绝 roll）",
                "重复开团门禁（已开团存档禁止重复 start）",
                "输入非空校验与主角/同伴生死状态门禁",
            ],
        },
        {
            "node": "check_dispatch_gate",
            "name": "检定分流与挂起门禁",
            "rules": [
                "NPC 检定或 auto_roll 立即结算并路由至 dm_followup",
                "玩家手动检定写入 pending_checks，锁定 phase='awaiting_roll' 并中断回合",
                "无检定则直接放行至 pc_vital_gate",
            ],
        },
        {
            "node": "pc_vital_gate",
            "name": "主角生死与心智终局门禁",
            "rules": [
                "检测主角是否进入死亡 / 永久疯狂 / 赛博精神病",
                "触发时切换 phase='ended'、发出系统终局通告并跳过同伴常规闲聊",
            ],
        },
        {
            "node": "companion_schedule_gate",
            "name": "同伴调度门禁",
            "rules": [
                "自动剔除已静音（muted）与已阵亡（死亡）同伴",
                "无可用同伴时跳过 companions_act 直接进入 end_round",
            ],
        },
    ]
    return {
        "engine": "langgraph",
        "phases": ["idle", "awaiting_roll", "ended"],
        "nodes": nodes,
        "edges": edges,
        "gates": gates,
        "mermaid": mermaid,
    }
