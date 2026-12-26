"""玩家随身个人终端与只读智能助理（FEAT-003）。

提供个人终端仪表盘聚合、待办 CRUD 与纯只读问答：
- 严格防剧透边界：绝不读取或输出 secrets、dm_outline、turn_snapshots、
  未揭露反派真名/阴谋（adversary_clocks）以及其他角色的私人/未亲历记忆。
- 智能助理查询完全只读，不推进回合、不修改游戏时钟、变量、消息或阶段。
"""

from typing import Any, Dict, List, Optional

from .assets import describe_location
from .models import MemoryEntry, SessionState, TerminalAssistantTurn, TodoItem
from .world_clock import format_clock_brief, format_game_time

MAX_ASSISTANT_HISTORY = 30
_ALLOWED_PRIORITIES = ("low", "normal", "high")
_ALLOWED_TODO_FIELDS = {"title", "detail", "priority", "done", "phase", "due_minute"}


# -------------------- 可见记忆脱敏过滤 --------------------


def _is_memory_visible_to_pc(entry: MemoryEntry, pc_name: str) -> bool:
    """判定记忆条目是否允许出现在玩家个人终端中。"""
    vis = entry.visibility or "public"
    if vis == "public":
        return True
    if vis == "private":
        return bool(pc_name) and entry.owner.strip() == pc_name
    if vis == "witnessed":
        return not pc_name or pc_name in (entry.witnesses or [])
    if vis == "hearsay":
        return not pc_name or pc_name in (entry.known_by or [])
    # ooc 等非角色内记录不进入终端知识库
    return False


def _collect_sanitized_context(state: SessionState) -> Dict[str, Any]:
    """收集严格脱敏的玩家已知上下文（不含私密设定、大纲、快照与幕后反派）。"""
    pc_name = (state.persona.name or "").strip()
    visible_memories = [
        m.content.strip()
        for m in state.memory_entries
        if m.content.strip() and _is_memory_visible_to_pc(m, pc_name)
    ][-15:]

    clock_info = format_game_time(state.game_clock)
    assets_data = [
        {
            "asset_id": a.asset_id,
            "name": a.name,
            "category": a.category,
            "owner": a.owner + (f"（领用：{a.holder}）" if a.holder else ""),
            "location": describe_location(a, state.assets),
            "status": a.status,
            "equipped": a.equipped,
            "modifiers": a.modifiers,
            "notes": a.notes,
        }
        for a in state.assets
    ]
    return {
        "pc_name": pc_name,
        "clock_info": clock_info,
        "clock_brief": format_clock_brief(state.game_clock),
        "scene": state.scene.model_dump(),
        "summary": (state.summary or "").strip(),
        "todos": [t.model_dump() for t in state.terminal.todos if t.phase not in ("已取消","已失效")],
        "appointments": [a.model_dump() for a in state.game_clock.appointments],
        "projects": [p.model_dump() for p in state.game_clock.projects],
        "assets": assets_data,
        "visible_memories": visible_memories,
    }


def _format_sanitized_prompt_context(data: Dict[str, Any]) -> str:
    """将脱敏后的终端数据格式化为助理提示词上下文文本。"""
    parts: List[str] = [f"【统一游戏时钟】\n{data['clock_brief']}"]

    scene = data["scene"]
    scene_items = []
    if scene.get("location"):
        scene_items.append(f"地点：{scene['location']}")
    if scene.get("time"):
        scene_items.append(f"时间：{scene['time']}")
    if scene.get("mood"):
        scene_items.append(f"氛围：{scene['mood']}")
    if scene_items:
        parts.append("【当前公开场景】\n" + "｜".join(scene_items))

    todos = data["todos"]
    if todos:
        lines = [
            f"- [{'x' if t['done'] else ' '}] ({t['priority']}) {t['title']}"
            + (f"：{t['detail']}" if t.get("detail") else "")
            for t in todos
        ]
        parts.append("【个人待办清单】\n" + "\n".join(lines))

    appts = data["appointments"]
    if appts:
        lines = [
            f"- [{a['status']}] {a['title']}"
            + (f" @{a['location']}" if a.get("location") else "")
            + (f"（对手方：{a['counterparty']}）" if a.get("counterparty") else "")
            for a in appts
        ]
        parts.append("【预约日程】\n" + "\n".join(lines))

    projs = data["projects"]
    if projs:
        lines = [
            f"- [{p['status']}] {p['title']}：{p['elapsed_minutes']}/{p['required_minutes']}分钟"
            for p in projs
        ]
        parts.append("【长期工程】\n" + "\n".join(lines))

    assets = data["assets"]
    if assets:
        lines = [
            f"- {a['asset_id']} {a['name']}｜归属：{a['owner'] or '未登记'}｜位置：{a['location']}｜状态：{a['status']}"
            + ("（已装备）" if a.get("equipped") else "")
            for a in assets
        ]
        parts.append("【重要资产台账】\n" + "\n".join(lines))

    if data["summary"]:
        parts.append(f"【公开剧情摘要】\n{data['summary']}")

    if data["visible_memories"]:
        parts.append("【本人已知/公开线索】\n" + "\n".join(f"- {m}" for m in data["visible_memories"]))

    return "\n\n".join(parts)


def _local_terminal_fallback(question: str, data: Dict[str, Any]) -> str:
    """无可用 LLM 或调用异常时的确定性本地终端摘要兜底。"""
    q = (question or "").strip()
    pending_todos = [t for t in data["todos"] if not t["done"] and t["phase"] not in ("已取消","已失效")]
    upcoming_appts = [a for a in data["appointments"] if a["status"] in ("pending", "due")]
    active_projs = [p for p in data["projects"] if p["status"] == "active"]

    lines = [f"时间：{data['clock_info']['formatted']}"]
    if any(k in q for k in ("待办", "任务", "todo", "清单")):
        if pending_todos:
            lines.append("未完成待办：" + "、".join(t["title"] for t in pending_todos[:5]))
        else:
            lines.append("当前暂无未完成待办事项。")
    elif any(k in q for k in ("预约", "日程", "行程", "见面")):
        if upcoming_appts:
            lines.append("待办预约：" + "、".join(f"{a['title']}({a['status']})" for a in upcoming_appts[:5]))
        else:
            lines.append("当前暂无待处理预约。")
    elif any(k in q for k in ("工程", "进度", "维修", "改装", "项目")):
        if active_projs:
            lines.append(
                "活跃工程："
                + "、".join(
                    f"{p['title']}({p['elapsed_minutes']}/{p['required_minutes']}m)"
                    for p in active_projs[:5]
                )
            )
        else:
            lines.append("当前暂无进行中的长期工程。")
    elif any(k in q for k in ("资产", "装备", "物品", "武器", "台账", "AST")):
        if data["assets"]:
            lines.append(
                "已登记资产："
                + "、".join(f"{a['asset_id']} {a['name']}({a['status']})" for a in data["assets"][:6])
            )
        else:
            lines.append("当前台账暂无登记的重要资产。")
    else:
        lines.append(
            f"未完成待办 {len(pending_todos)} 项｜预约 {len(upcoming_appts)} 项｜"
            f"活跃工程 {len(active_projs)} 项｜已登记资产 {len(data['assets'])} 件。"
        )
        if data["visible_memories"]:
            lines.append("近期已知线索：" + data["visible_memories"][-1])

    return "（终端本地摘要）" + "\n".join(lines)


# -------------------- 仪表盘聚合 --------------------


def build_terminal_dashboard(state: SessionState) -> Dict[str, Any]:
    """构建玩家个人终端仪表盘视图（严格剔除私密设定、大纲、快照与幕后反派信息）。"""
    return {
        "game_clock": format_game_time(state.game_clock),
        "clock_brief": format_clock_brief(state.game_clock),
        "todos": [t.model_dump() for t in state.terminal.todos],
        "appointments": [a.model_dump() for a in state.game_clock.appointments],
        "projects": [p.model_dump() for p in state.game_clock.projects],
        "assets": [a.model_dump() for a in state.assets],
        "scene": state.scene.model_dump(),
        "assistant_history": [h.model_dump() for h in state.terminal.assistant_history],
    }


# -------------------- 待办清单 CRUD --------------------


def add_todo(
    state: SessionState,
    title: str,
    detail: str = "",
    priority: str = "normal",
    due_minute: Optional[int] = None,
) -> TodoItem:
    """新增一条个人终端待办事项。"""
    cleaned_title = (title or "").strip()
    if not cleaned_title:
        raise ValueError("待办标题不能为空")
    norm_priority = priority if priority in _ALLOWED_PRIORITIES else "normal"
    item = TodoItem(
        title=cleaned_title,
        detail=(detail or "").strip(),
        priority=norm_priority,  # type: ignore[arg-type]
        due_minute=int(due_minute) if due_minute is not None else None,
    )
    state.terminal.todos.append(item)
    return item


def update_todo(state: SessionState, todo_id: str, **updates: Any) -> Optional[TodoItem]:
    """按 ID 更新待办事项字段，未找到返回 None。"""
    target_id = (todo_id or "").strip()
    for item in state.terminal.todos:
        if item.id != target_id:
            continue
        for key, value in updates.items():
            if key not in _ALLOWED_TODO_FIELDS:
                continue
            if key == "title" and value is not None:
                cleaned = str(value).strip()
                if cleaned:
                    item.title = cleaned
            elif key == "detail" and value is not None:
                item.detail = str(value).strip()
            elif key == "priority" and value in _ALLOWED_PRIORITIES:
                item.priority = value  # type: ignore[assignment]
            elif key == "phase" and value in ("计划中","待处理","进行中","等待中","已取消","已失效"):
                item.phase = value
                item.done = False
            elif key == "done" and value is not None:
                item.done = bool(value)
            elif key == "due_minute":
                item.due_minute = int(value) if value is not None else None
        return item
    return None


def delete_todo(state: SessionState, todo_id: str) -> bool:
    """按 ID 删除待办事项，返回是否实际删除。"""
    target_id = (todo_id or "").strip()
    for t in state.terminal.todos:
        if t.parent == target_id:
            t.parent = ""
    before = len(state.terminal.todos)
    state.terminal.todos = [t for t in state.terminal.todos if t.id != target_id]
    return len(state.terminal.todos) < before


# -------------------- 只读智能助理问答 --------------------


def ask_terminal_assistant(
    state: SessionState,
    client: Any,
    question: str,
) -> TerminalAssistantTurn:
    """只读查询随身个人终端智能助理（仅读取本人已知与公开信息，不修改跑团状态）。"""
    q = (question or "").strip()
    if not q:
        raise ValueError("提问内容不能为空")

    data = _collect_sanitized_context(state)
    context_text = _format_sanitized_prompt_context(data)

    answer = ""
    if client is not None and hasattr(client, "chat_completion"):
        messages = [
            {
                "role": "system",
                "content": (
                    "你是玩家的随身个人终端智能助理（只读查询模式）。\n"
                    "请仅依据下方提供的公开与玩家本人已知数据，简明、准确地用中文回答提问；"
                    "不消耗回合，不编造未知情报，若信息不足请如实说明。"
                ),
            },
            {
                "role": "user",
                "content": f"{context_text}\n\n【玩家提问】\n{q}",
            },
        ]
        try:
            raw = client.chat_completion(messages, temperature=0.3)
            answer = (raw or "").strip()
        except Exception:
            answer = ""

    if not answer:
        answer = _local_terminal_fallback(q, data)

    turn = TerminalAssistantTurn(question=q, answer=answer)
    state.terminal.assistant_history.append(turn)
    if len(state.terminal.assistant_history) > MAX_ASSISTANT_HISTORY:
        state.terminal.assistant_history = state.terminal.assistant_history[-MAX_ASSISTANT_HISTORY:]
    return turn
