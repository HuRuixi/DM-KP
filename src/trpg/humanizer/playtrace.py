"""跑团交互轨迹脱敏提取、分支重置树线性化与双角色合成树生成。

安全边界：严禁读取或导出 `secrets`、`dm_outline`、`turn_snapshots`、
`adversary_clocks`、`memory_entries`、OOC 消息及系统消息。
"""

import json
import re
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from .input_normalizer import normalize_player_input_for_prompt

_STATE_MARKER = "<<<STATE>>>"


# -------------------- 轨迹数据模型 --------------------


class PlaytraceTurn(BaseModel):
    """单轮玩家行动与主持人响应轨迹记录。"""

    turn_index: int = Field(..., ge=0, description="回合序号（从 0 开始）")
    raw_action: str = Field(default="", description="玩家原始输入文本")
    normalized_action: str = Field(default="", description="规整后的玩家行动文本")
    result: str = Field(default="", description="该轮选定的公开旁白结果")
    swipes: List[str] = Field(default_factory=list, description="该轮公开候选回复列表（Swipes）")
    active_swipe: int = Field(default=0, ge=0, description="当前选中的候选下标")


class PlaytraceDocument(BaseModel):
    """脱敏后的会话交互轨迹文档（仅包含玩家可见的公开内容）。"""

    session_id: str = Field(default="", description="会话 ID")
    title: str = Field(default="", description="冒险标题")
    ruleset: str = Field(default="freeform", description="规则集 ID")
    pinned_context: str = Field(default="", description="仅由公开字段拼装的锁定背景")
    opening: str = Field(default="", description="首轮玩家行动前的开场叙述")
    turns: List[PlaytraceTurn] = Field(default_factory=list, description="公开交互回合列表")
    rating: Optional[int] = Field(default=None, description="可选会话评分（1-10）")
    feedback: str = Field(default="", description="可选会话反馈文本")


# -------------------- 会话轨迹脱敏提取 --------------------


def _strip_state_suffix(text: str) -> str:
    """剥离可能残留的 <<<STATE>>> 状态补丁载荷。"""
    if not text:
        return ""
    return text.split(_STATE_MARKER, 1)[0].strip()


def _build_public_pinned_context(state: Any) -> str:
    """严格仅从公开字段构建 pinned_context，绝不触碰任何私密或幕后状态。"""
    lines: List[str] = []
    title = str(getattr(state, "title", "") or "").strip()
    ruleset = str(getattr(state, "ruleset", "freeform") or "freeform").strip()
    scenario = str(getattr(state, "scenario", "") or "").strip()

    if title:
        lines.append(f"冒险标题：{title}")
    if ruleset:
        lines.append(f"规则集：{ruleset}")
    if scenario:
        lines.append(f"公开背景：{scenario}")

    persona = getattr(state, "persona", None)
    if persona is not None:
        p_name = str(getattr(persona, "name", "") or "").strip()
        p_desc = str(getattr(persona, "description", "") or "").strip()
        if p_name and p_desc:
            lines.append(f"主角人设：{p_name}——{p_desc}")
        elif p_name:
            lines.append(f"主角人设：{p_name}")
        elif p_desc:
            lines.append(f"主角人设：{p_desc}")

    return "\n".join(lines)


def extract_session_playtrace(
    state: Any,
    *,
    normalize_inputs: bool = True,
) -> PlaytraceDocument:
    """从 SessionState 安全提取脱敏交互轨迹。

    严格排除：
    - `kind == "system"` 与 `meta.get("ooc") is True` 的消息；
    - `secrets`、`dm_outline`、`turn_snapshots`、`adversary_clocks`、`memory_entries`。
    """
    pinned_context = _build_public_pinned_context(state)
    norm_mode: Literal["adventure_2nd_person", "delimiter_only"] = (
        "adventure_2nd_person" if normalize_inputs else "delimiter_only"
    )

    messages = getattr(state, "messages", None) or []
    opening_parts: List[str] = []
    turns: List[PlaytraceTurn] = []

    seen_user = False
    cur_raw_action: Optional[str] = None
    cur_dm_parts: List[str] = []
    cur_swipes: List[str] = []
    cur_active_swipe: int = 0

    def _flush_turn() -> None:
        nonlocal cur_raw_action, cur_dm_parts, cur_swipes, cur_active_swipe
        if cur_raw_action is None:
            return
        result_text = "\n".join(p for p in cur_dm_parts if p).strip()
        if result_text or cur_swipes:
            norm_act = normalize_player_input_for_prompt(cur_raw_action, mode=norm_mode)
            safe_active = cur_active_swipe
            if cur_swipes:
                safe_active = max(0, min(cur_active_swipe, len(cur_swipes) - 1))
            else:
                safe_active = 0
            turns.append(
                PlaytraceTurn(
                    turn_index=len(turns),
                    raw_action=cur_raw_action,
                    normalized_action=norm_act,
                    result=result_text,
                    swipes=list(cur_swipes),
                    active_swipe=safe_active,
                )
            )
        cur_raw_action = None
        cur_dm_parts = []
        cur_swipes = []
        cur_active_swipe = 0

    for msg in messages:
        kind = str(getattr(msg, "kind", "") or "")
        meta = getattr(msg, "meta", None)
        if not isinstance(meta, dict):
            meta = {}
        if kind == "system" or meta.get("ooc") is True:
            continue

        content = _strip_state_suffix(str(getattr(msg, "content", "") or ""))
        if kind == "user":
            if seen_user:
                _flush_turn()
            seen_user = True
            cur_raw_action = content
        elif kind == "dm":
            if not seen_user:
                if content:
                    opening_parts.append(content)
            else:
                if content:
                    cur_dm_parts.append(content)
                raw_swipes = meta.get("swipes")
                if isinstance(raw_swipes, list) and raw_swipes:
                    cleaned_swipes = [
                        _strip_state_suffix(str(s))
                        for s in raw_swipes
                        if isinstance(s, str) and _strip_state_suffix(str(s))
                    ]
                    if cleaned_swipes:
                        cur_swipes = cleaned_swipes
                        raw_idx = meta.get("swipe_index", 0)
                        try:
                            cur_active_swipe = int(raw_idx)
                        except (TypeError, ValueError):
                            cur_active_swipe = 0

    if seen_user:
        _flush_turn()

    raw_rating = getattr(state, "session_rating", None)
    rating: Optional[int] = raw_rating if isinstance(raw_rating, int) else None
    feedback = str(getattr(state, "session_feedback", "") or "")

    return PlaytraceDocument(
        session_id=str(getattr(state, "session_id", "") or ""),
        title=str(getattr(state, "title", "") or ""),
        ruleset=str(getattr(state, "ruleset", "freeform") or "freeform"),
        pinned_context=pinned_context,
        opening="\n".join(opening_parts).strip(),
        turns=turns,
        rating=rating,
        feedback=feedback,
    )


# -------------------- 分支重置树线性化 --------------------


def _format_aid2_sample(segments: List[str]) -> str:
    """组装 AI Dungeon 2 风格单条起止文本样本。"""
    body = "\n".join(s.strip() for s in segments if s and s.strip())
    return f"<|startoftext|>{body}<|endoftext|>"


def _format_jsonl_sample(
    pinned_context: str,
    opening: str,
    pairs: List[Tuple[str, str]],
) -> str:
    """组装 ChatML/OpenAI 兼容 JSONL 单行消息样本。"""
    msgs: List[Dict[str, str]] = []
    if pinned_context and pinned_context.strip():
        msgs.append({"role": "system", "content": pinned_context.strip()})
    if opening and opening.strip():
        msgs.append({"role": "assistant", "content": opening.strip()})
    for action, result in pairs:
        if action and action.strip():
            msgs.append({"role": "user", "content": action.strip()})
        if result and result.strip():
            msgs.append({"role": "assistant", "content": result.strip()})
    return json.dumps({"messages": msgs}, ensure_ascii=False)


def _linearize_document(
    doc: PlaytraceDocument,
    output_format: Literal["aid2_text", "jsonl_messages"],
) -> List[str]:
    """对 PlaytraceDocument 执行主轨完整累积 + 备选 Swipe 分支重置线性化。"""
    examples: List[str] = []

    # 1. 主轨迹（每轮取 active_swipe 或 result）
    primary_segments: List[str] = []
    if doc.pinned_context.strip():
        primary_segments.append(doc.pinned_context.strip())
    if doc.opening.strip():
        primary_segments.append(doc.opening.strip())
    primary_pairs: List[Tuple[str, str]] = []

    primary_results: List[str] = []
    for turn in doc.turns:
        action = (turn.normalized_action or turn.raw_action).strip()
        if turn.swipes and 0 <= turn.active_swipe < len(turn.swipes):
            chosen_res = turn.swipes[turn.active_swipe].strip()
        else:
            chosen_res = turn.result.strip()
        primary_results.append(chosen_res)
        if action:
            primary_segments.append(action)
        if chosen_res:
            primary_segments.append(chosen_res)
        primary_pairs.append((action, chosen_res))

    if primary_segments or primary_pairs:
        if output_format == "aid2_text":
            examples.append(_format_aid2_sample(primary_segments))
        else:
            examples.append(_format_jsonl_sample(doc.pinned_context, doc.opening, primary_pairs))

    # 2. 备选 Swipe 分支重置：仅保留 pinned_context + 直接上一轮结果 + 本轮行动 + 备选回复
    for idx, turn in enumerate(doc.turns):
        if len(turn.swipes) <= 1:
            continue
        primary_idx = (
            turn.active_swipe if 0 <= turn.active_swipe < len(turn.swipes) else 0
        )
        parent_result = doc.opening.strip() if idx == 0 else primary_results[idx - 1]
        action = (turn.normalized_action or turn.raw_action).strip()

        for swipe_i, alt_res in enumerate(turn.swipes):
            if swipe_i == primary_idx:
                continue
            alt_clean = alt_res.strip()
            if not alt_clean:
                continue
            if output_format == "aid2_text":
                segs = [doc.pinned_context, parent_result, action, alt_clean]
                examples.append(_format_aid2_sample(segs))
            else:
                examples.append(
                    _format_jsonl_sample(
                        doc.pinned_context, parent_result, [(action, alt_clean)]
                    )
                )

    return examples


def _linearize_tree_dict(
    tree: Dict[str, Any],
    output_format: Literal["aid2_text", "jsonl_messages"],
) -> List[str]:
    """对递归分支树字典执行分支重置树线性化（防止开场前缀过拟合）。

    规则：
    - `children[0]` 继承父节点的完整累积前缀；
    - 兄弟分支 `children[i]`（`i >= 1`）重置前缀为 `pinned_context + immediate_parent["result"]`。
    """
    pinned = str(tree.get("pinned_context", "") or "").strip()
    root_result = str(tree.get("result", "") or "").strip()
    examples: List[str] = []

    def _walk(
        node: Dict[str, Any],
        acc_segments: List[str],
        base_opening: str,
        acc_pairs: List[Tuple[str, str]],
    ) -> None:
        children = node.get("children") or []
        if not children:
            if output_format == "aid2_text":
                examples.append(_format_aid2_sample(acc_segments))
            else:
                examples.append(_format_jsonl_sample(pinned, base_opening, acc_pairs))
            return

        parent_res = str(node.get("result", "") or "").strip()
        for idx, child in enumerate(children):
            if not isinstance(child, dict):
                continue
            act = str(child.get("action", "") or "").strip()
            res = str(child.get("result", "") or "").strip()
            if idx == 0:
                next_segs = list(acc_segments)
                if act:
                    next_segs.append(act)
                if res:
                    next_segs.append(res)
                next_pairs = list(acc_pairs) + [(act, res)]
                _walk(child, next_segs, base_opening, next_pairs)
            else:
                reset_segs = [s for s in (pinned, parent_res, act, res) if s]
                reset_pairs = [(act, res)]
                _walk(child, reset_segs, parent_res, reset_pairs)

    init_segments = [s for s in (pinned, root_result) if s]
    _walk(tree, init_segments, root_result, [])
    return examples


def linearize_playtrace_tree(
    doc_or_tree: Any,
    *,
    output_format: Literal["aid2_text", "jsonl_messages"] = "aid2_text",
) -> List[str]:
    """将 PlaytraceDocument 或递归分支树字典线性化为分支重置样本列表。"""
    if isinstance(doc_or_tree, PlaytraceDocument):
        return _linearize_document(doc_or_tree, output_format=output_format)
    if isinstance(doc_or_tree, dict):
        return _linearize_tree_dict(doc_or_tree, output_format=output_format)
    raise TypeError("doc_or_tree 必须是 PlaytraceDocument 或递归树字典")


# -------------------- 双角色合成交互树生成 --------------------

_FALLBACK_ACTIONS_BY_RULESET: Dict[str, List[str]] = {
    "coc7": [
        "仔细检查现场遗留的物件与文字痕迹",
        "低声向在场知情者打探异变前的细节",
        "退后半步观察四周出口并保持戒备",
        "试探性开启半掩的门缝查看内部动静",
    ],
    "dnd5e": [
        "举起火把查看石壁上的古老符文与机关",
        "压低声音侦察前方通道的脚步与气味",
        "检查散落的装备残片以判断此前发生的冲突",
        "做好防御姿态缓缓向前试探地面陷阱",
    ],
    "cpred": [
        "用便携终端扫描周围频段与隐藏监控节点",
        "顺着掩体边缘切角观察门口来人的武装情况",
        "核对加密芯片校验码并确认撤离路线",
        "压低嗓音向中间人试探交易底牌",
    ],
    "freeform": [
        "仔细检视眼前最反常的细节线索",
        "试探性询问身旁人物的真实意图",
        "环顾四周确认潜在退路与隐藏威胁",
        "谨慎触碰并检验当前关键物件",
    ],
}

_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•]|[0-9]+[.)、])\s*")


def _parse_proposed_actions(
    raw_text: str,
    branching: int,
    ruleset: str,
    depth_index: int,
) -> List[str]:
    """解析 Player-Agent 输出的候选玩家行动；不足时以确定性候补动作补齐。"""
    cleaned = _strip_state_suffix(raw_text or "")
    candidates: List[str] = []

    # 优先尝试解析 JSON 字符串数组
    bracket_start = cleaned.find("[")
    bracket_end = cleaned.rfind("]")
    if bracket_start != -1 and bracket_end > bracket_start:
        try:
            parsed = json.loads(cleaned[bracket_start : bracket_end + 1])
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, str) and item.strip():
                        candidates.append(item.strip())
        except json.JSONDecodeError:
            pass

    # 回退按行提取短行动句
    if not candidates:
        for line in cleaned.splitlines():
            s = _LIST_PREFIX_RE.sub("", line).strip()
            if not s or len(s) > 80:
                continue
            if s.startswith(("【", "{", "}", "```")):
                continue
            candidates.append(s)

    # 规范化并去重
    actions: List[str] = []
    seen: set[str] = set()
    for cand in candidates:
        norm = normalize_player_input_for_prompt(cand, mode="adventure_2nd_person")
        if norm and norm not in seen:
            seen.add(norm)
            actions.append(norm)
        if len(actions) >= branching:
            break

    # 若模型（如 FakeLLMClient）未返回足够区分度行动，则用确定性备选池补足
    fallback_pool = _FALLBACK_ACTIONS_BY_RULESET.get(
        (ruleset or "freeform").lower(), _FALLBACK_ACTIONS_BY_RULESET["freeform"]
    )
    offset = depth_index % len(fallback_pool)
    rotated = fallback_pool[offset:] + fallback_pool[:offset]
    for fb in rotated:
        if len(actions) >= branching:
            break
        norm = normalize_player_input_for_prompt(fb, mode="adventure_2nd_person")
        if norm and norm not in seen:
            seen.add(norm)
            actions.append(norm)

    return actions[:branching]


def generate_role_split_playtrace(
    client: Any,
    *,
    ruleset: str = "coc7",
    pinned_context: str = "",
    opening_prompt: str = "",
    depth: int = 2,
    branching: int = 2,
) -> Dict[str, Any]:
    """通过 Player-Agent 与 GM-Agent 角色分离提示词交替生成分支交互树。

    - Player-Agent 仅基于背景与最近 1-2 轮局部上下文，提出 `branching` 条差异化玩家行动；
    - GM-Agent 针对每条行动给出写实后果（包含阻力、代价或新变数），不盲目顺从；
    - 返回可直接交由 `linearize_playtrace_tree` 消费的递归树字典。
    """
    safe_depth = max(1, min(int(depth), 4))
    safe_branching = max(1, min(int(branching), 4))
    rs = (ruleset or "coc7").strip().lower()
    if rs == "cpred2049":
        rs = "cpred"

    context_text = (pinned_context or "").strip() or (
        f"规则集：{rs}\n公开背景：一场危机暗伏的桌面角色扮演调查刚刚展开。"
    )

    if opening_prompt and opening_prompt.strip():
        root_result = _strip_state_suffix(opening_prompt.strip())
    else:
        opening_raw = client.chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": "你是桌面角色扮演主持人（GM）。请用 2-3 句克制、有感官细节的中文给出开场局面，不要替玩家做决定。",
                },
                {"role": "user", "content": context_text},
            ],
            temperature=0.8,
        )
        root_result = _strip_state_suffix(str(opening_raw or "")) or "夜色沉静，眼前的线索正等待进一步查探。"

    def _expand_node(local_history: List[str], remaining_depth: int, cur_depth: int) -> List[Dict[str, Any]]:
        if remaining_depth <= 0:
            return []

        recent_ctx = "\n".join(local_history[-4:])
        player_raw = client.chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"你是桌面角色扮演玩家（Player-Agent）。请根据局势提出 {safe_branching} 条"
                        "彼此思路迥异、具体可执行的简短中文行动，每行一条，不要解释理由，不要替 GM 写结果。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"【背景】\n{context_text}\n\n【近期局面】\n{recent_ctx}",
                },
            ],
            temperature=0.9,
        )
        proposed_actions = _parse_proposed_actions(
            str(player_raw or ""), safe_branching, rs, cur_depth
        )

        children: List[Dict[str, Any]] = []
        for action in proposed_actions:
            gm_raw = client.chat_completion(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是桌面角色扮演主持人（GM-Agent）。请基于客观逻辑与风险裁决玩家行动的直接后果，"
                            "允许出现阻力、代价、意外线索或局势恶化，不要盲目默认成功，也不要替玩家续写下一步行动。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"【背景】\n{context_text}\n\n"
                            f"【近期局面】\n{recent_ctx}\n\n"
                            f"【玩家行动】\n{action}"
                        ),
                    },
                ],
                temperature=0.8,
            )
            outcome = _strip_state_suffix(str(gm_raw or "")) or "行动触发了新的环境变化，局势随之收紧。"
            next_history = local_history + [action, outcome]
            grandchildren = _expand_node(next_history, remaining_depth - 1, cur_depth + 1)
            children.append(
                {
                    "action": action,
                    "result": outcome,
                    "children": grandchildren,
                }
            )
        return children

    return {
        "ruleset": rs,
        "pinned_context": context_text,
        "result": root_result,
        "children": _expand_node([root_result], safe_depth, 0),
    }
