"""TRPG 会话编排：play() 事件流、检定挂起/结算、角色表补丁、撤销快照、摘要折叠与 wiki 维护。"""

import inspect
import json
import random
from typing import Any, Dict, Iterator, List, Optional, Tuple

from writing_assistant import (
    MAX_ADVERSARY_CLOCKS,
    AdversaryClock,
    DeepSeekClient,
    WorldWikiAgent,
    seed_adversary_clocks,
)

from .character_agent import CharacterAgent
from .dm_agent import DMAgent, split_dm_output
from .graph import build_trpg_turn_graph, run_trpg_turn, sync_session_phase
from .models import (
    CampaignPrep,
    CharacterCard,
    CharacterSheet,
    ChatMessage,
    CheckRequest,
    CheckResult,
    MemoryEntry,
    Persona,
    SessionPatch,
    SessionState,
    SheetChange,
)
from .preset_wikis import build_world_wiki_from_preset, default_preset_for_ruleset
from .pipeline import (
    ContextInspectionReport,
    ParsedPlayerInput,
    TRPGPipeline,
    ValidationReport,
)
from .prompts import _substitute, build_prep_messages, build_summary_messages
from .rules import get_ruleset
from .state_policy import tracked_keys, variable_error, write_variable
from .world_clock import advance_game_clock, infer_turn_minutes


def build_wiki_seed_text(
    title: str,
    scenario: str,
    cards: List[CharacterCard],
    persona: Persona,
) -> str:
    """构造初始 wiki 的种子文本：战役背景 + 角色卡 + 玩家角色。

    开团时经 WorldWikiAgent.generate() 摄入，生成带设定深度的初始 wiki。
    """
    parts = [f"【冒险标题】{title}"]
    if scenario.strip():
        parts.append(f"【战役背景】\n{scenario.strip()}")
    if cards:
        lines = []
        for card in cards:
            line = f"- {card.name}：{card.description or '（无描述）'}"
            if card.personality:
                line += f"｜性格：{card.personality}"
            lines.append(line)
        parts.append("【出场角色】\n" + "\n".join(lines))
    if persona.description.strip():
        parts.append(f"【玩家角色 {persona.name}】\n{persona.description.strip()}")
    return "\n\n".join(parts)


def save_turn_snapshot(state: SessionState) -> None:
    """手动修改与回合共用撤销栈。"""
    snap = {"message_count": len(state.messages),
            "state_json": state.model_dump_json(exclude={"turn_snapshots"})}
    state.turn_snapshots = [*state.turn_snapshots, snap][-TRPGSession.MAX_TURN_SNAPSHOTS:]


class TRPGSession:
    """一个进行中的 TRPG 会话（内存态；持久化由 TRPGStore 负责）。"""

    MAX_SPEAKERS_PER_ROUND = 3  # 单轮最多发言角色数，防爆炸
    MAX_TURN_SNAPSHOTS = 10  # 最多保留撤销快照数
    SUMMARY_FOLD_THRESHOLD = 6000  # 未摘要消息超过该字数时折叠进滚动摘要
    SUMMARY_KEEP_RECENT = 6  # 折叠后至少保留最近 N 条原文消息

    def __init__(
        self,
        state: SessionState,
        client: DeepSeekClient,
        wiki_agent: Optional[WorldWikiAgent] = None,
        rng: Optional[random.Random] = None,
        pipeline: Optional[TRPGPipeline] = None,
    ):
        self.state = state
        self.client = client
        self.pipeline = pipeline or TRPGPipeline.default()
        self.dm = DMAgent(client)
        self.character_agent = CharacterAgent(client)
        self.wiki_agent = wiki_agent  # 增量维护用；为 None 时跳过自动维护
        self.rng = rng or random.Random()
        sync_session_phase(self)
        self._turn_graph = build_trpg_turn_graph(self)

    # -------------------- 消息与公开状态 --------------------
    def _present_characters(self) -> List[str]:
        """计算当前在场角色名单（用于 BUG-004 / ENH-003 消息在场标签）。"""
        present: List[str] = []
        if self.state.mode == "扮演" and self.state.persona.name.strip():
            present.append(self.state.persona.name.strip())
        try:
            from .pipeline.scheduler import is_character_present  # type: ignore[attr-defined]
        except Exception:
            is_character_present = None
        for card in self.state.characters:
            if card.name in self.state.muted or self._is_dead(card):
                continue
            if is_character_present is not None:
                try:
                    if not is_character_present(self.state, card):
                        continue
                except Exception:
                    pass
            if card.name not in present:
                present.append(card.name)
        return present

    def _is_readonly_ooc(self, parsed_input: Optional[ParsedPlayerInput]) -> bool:
        return parsed_input is not None and (
            parsed_input.intent == "ooc_query" or bool(parsed_input.preserve_world_state)
        )

    def _is_any_ooc(self, parsed_input: Optional[ParsedPlayerInput]) -> bool:
        return parsed_input is not None and (
            parsed_input.intent in ("correction", "ooc", "ooc_query")
            or bool(parsed_input.preserve_world_state)
        )

    def _append(self, name: str, kind: str, content: str, meta: Optional[Dict[str, Any]] = None) -> ChatMessage:
        m = dict(meta or {})
        if kind in ("user", "dm", "character") and not m.get("ooc") and "present" not in m:
            m["present"] = self._present_characters()
        msg = ChatMessage(name=name, kind=kind, content=content, meta=m)
        self.state.messages.append(msg)
        return msg

    def add_system_note(self, content: str, meta: Optional[Dict[str, Any]] = None) -> ChatMessage:
        """添加系统消息（检定结果、状态变更通知），DM 下轮可见。"""
        return self._append("系统", "system", content, meta=meta)

    def _public_state(self) -> Dict[str, Any]:
        """导出可安全下发给前端的会话状态（剥离私密字段与未揭露的反派阴谋/真名）。"""
        data = self.state.model_dump()
        data.pop("secrets", None)
        data.pop("dm_outline", None)
        data.pop("turn_snapshots", None)
        data["adversary_clocks"] = [c.to_public_dict() for c in self.state.adversary_clocks]
        return data

    def _event_state(self) -> Dict[str, Any]:
        return {"type": "state", "state": self._public_state()}

    # -------------------- 撤销快照 --------------------
    def _save_snapshot(self) -> None:
        """保存当前状态快照（不含 turn_snapshots 防止指数膨胀）。"""
        save_turn_snapshot(self.state)

    def undo_last_turn(self) -> bool:
        """撤销最近一步：恢复 turn_snapshots 末尾快照并弹出。"""
        if not self.state.turn_snapshots:
            return False
        snap = self.state.turn_snapshots.pop()
        remaining_snaps = list(self.state.turn_snapshots)
        wiki = self.state.wiki
        msg_count = int(snap.get("message_count", len(self.state.messages)))
        kept_messages = list(self.state.messages[: max(0, msg_count)])

        restored = SessionState(**json.loads(snap["state_json"]))
        restored.asset_seq = max(self.state.asset_seq, restored.asset_seq)
        # 原地更新 self.state 保证外部持有的引用一致
        for field_name in SessionState.model_fields:
            if field_name in ("messages", "wiki", "turn_snapshots"):
                continue
            setattr(self.state, field_name, getattr(restored, field_name))
        self.state.turn_snapshots = remaining_snaps
        self.state.messages = kept_messages
        self.state.wiki = wiki
        sync_session_phase(self)
        return True

    # -------------------- 角色表查找与补丁 --------------------
    def _is_pc_actor(self, actor: str) -> bool:
        a = (actor or "").strip()
        if not a:
            return False
        pc_name = self.state.persona.name.strip()
        if a == pc_name or a.lower() in ("pc", "player", "玩家", "调查员"):
            return True
        if self.state.persona.sheet and a == self.state.persona.sheet.name.strip():
            return True
        return False

    def _find_sheet(self, actor: str) -> Optional[CharacterSheet]:
        if self._is_pc_actor(actor):
            return self.state.persona.sheet
        card = self._find_card(actor)
        return card.sheet if card is not None else None

    def _apply_state_patches(self, patch: SessionPatch) -> List[str]:
        """把状态补丁确定性写入 variables：field==variable 时写 variables[target]，
        其余写 variables[field][target]。返回已应用项的描述列表。"""
        applied: List[str] = []
        names = tracked_keys(self.state)
        for change in patch.state_changes:
            if variable_error(self.state.variables, change, names):
                continue
            write_variable(self.state.variables, change, self.state.round)
            applied.append(f"{change.target}.{change.field}={change.value}")
        return applied

    def _apply_sheet_changes(self, changes: List[SheetChange]) -> List[str]:
        """经规则集将 sheet_changes 确定性写回对应角色表。"""
        if not changes:
            return []
        ruleset = get_ruleset(self.state.ruleset)
        applied: List[str] = []
        for change in changes:
            sheet = self._find_sheet(change.actor)
            if sheet is None:
                continue
            desc = ruleset.apply_change(sheet, change, rng=self.rng)
            if desc:
                applied.append(f"{sheet.name}：{desc}")
        return applied

    def _apply_patch_meta(self, patch: SessionPatch) -> List[ChatMessage]:
        """应用补丁中除旁白外的全部副作用（variables / sheet / scene / suggested_actions / wiki_notes）。"""
        msgs: List[ChatMessage] = []
        applied = self._apply_state_patches(patch)
        applied.extend(self._apply_sheet_changes(patch.sheet_changes))
        if applied:
            msgs.append(self._append("系统", "system", "状态变更：" + "；".join(applied)))

        if patch.asset_updates:
            try:
                from .assets import apply_asset_updates

                asset_msgs = apply_asset_updates(
                    self.state, patch.asset_updates, current_round=self.state.round
                )
                if asset_msgs:
                    msgs.append(self._append("系统", "system", "资产变更：" + "；".join(asset_msgs)))
            except ImportError:
                pass

        if patch.scene is not None:
            if patch.scene.location:
                self.state.scene.location = patch.scene.location
            if patch.scene.time:
                self.state.scene.time = patch.scene.time
            if patch.scene.mood:
                self.state.scene.mood = patch.scene.mood

        if patch.suggested_actions:
            self.state.suggested_actions = list(patch.suggested_actions[:4])

        if patch.wiki_notes.strip():
            self.state.pending_wiki_notes.append(patch.wiki_notes.strip())
        return msgs

    def _apply_dm_patch(self, patch: SessionPatch) -> List[ChatMessage]:
        """应用 DM 旁白与状态补丁（非流式封装路径使用）。"""
        msgs = [self._append("DM", "dm", patch.narration)]
        _, _, notes = self._validate_and_apply_patch(patch)
        msgs += notes
        return msgs

    # -------------------- 检定结算 --------------------
    def _resolve_check(self, req: CheckRequest) -> Tuple[CheckResult, ChatMessage]:
        ruleset = get_ruleset(self.state.ruleset)
        sheet = self._find_sheet(req.actor)
        kwargs: Dict[str, Any] = {"rng": self.rng}
        try:
            params = inspect.signature(ruleset.resolve).parameters
            if "assets" in params:
                from .asset_identity import owner_binding
                try:
                    _, ref = owner_binding(self.state, req.actor or (sheet.name if sheet else ""))
                    kwargs["assets"] = [a for a in self.state.assets if (a.holder_ref or a.owner_ref) in ("", ref)]
                except ValueError:
                    kwargs["assets"] = []
            if "scene_location" in params:
                kwargs["scene_location"] = self.state.scene.location
        except (TypeError, ValueError):
            pass
        result = ruleset.resolve(req, sheet, **kwargs)
        msg = self.add_system_note(
            f"检定结果｜{result.detail}",
            meta={"check": result.model_dump()},
        )
        return result, msg

    def _synthesize_fallback_check(self, req: CheckRequest) -> CheckRequest:
        """重裁仍失败时按规则集确定性构造安全的属性/通用检定兜底（防静默跳过检定）。"""
        ruleset = get_ruleset(self.state.ruleset)
        sheet = self._find_sheet(req.actor)
        valid_attrs = ruleset.valid_attributes(sheet)
        reason_text = f"{req.target} {req.reason}"
        if ruleset.is_open_skill_system() or not valid_attrs:
            return req.model_copy(
                update={
                    "kind": "custom",
                    "target": req.target or "观察",
                    "dc": req.dc if req.dc is not None else 12,
                }
            )
        preferred = ["INT", "WIS", "TECH", "DEX", "REF", "POW", "COOL", "CHA", "EMP", "STR", "CON", "BODY"]
        if any(k in reason_text for k in ("躲", "闪", "跳", "潜", "手", "爬", "瞄", "射", "敏捷", "动作")):
            preferred = ["DEX", "REF", "INT", "POW", "WIS", "TECH"]
        elif any(k in reason_text for k in ("抗", "意志", "理智", "恐惧", "说服", "交涉", "威慑", "冷静")):
            preferred = ["POW", "COOL", "WIS", "CHA", "EMP", "INT"]
        elif any(k in reason_text for k in ("力", "撬", "撞", "砸", "摔", "搬", "耐", "毒", "体")):
            preferred = ["STR", "BODY", "CON", "DEX", "INT"]
        chosen = next((a for a in preferred if a in valid_attrs), valid_attrs[0])
        return req.model_copy(
            update={
                "kind": "attribute",
                "target": chosen,
                "reason": req.reason or f"替代原检定「{req.target}」",
            }
        )

    def _readjudicate_rejected_checks(
        self,
        rejected_checks: List[CheckRequest],
        existing_patch: Optional[SessionPatch],
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Tuple[SessionPatch, List[ChatMessage]]:
        """对被校验器拦截的非法技能检定执行最多 1 次自动重裁，仍无效则确定性兜底。"""
        base_patch = existing_patch.model_copy(deep=True) if existing_patch is not None else SessionPatch()
        if not rejected_checks:
            return base_patch, []

        ruleset = get_ruleset(self.state.ruleset)
        lines: List[str] = []
        for req in rejected_checks:
            sheet = self._find_sheet(req.actor)
            skills = ruleset.valid_skills(sheet)
            attrs = ruleset.valid_attributes(sheet)
            lines.append(
                f"- 角色：{req.actor}｜原类型：{req.kind}｜原目标：{req.target or '（空）'}"
                f"｜难度：{req.difficulty}｜DC：{req.dc}｜原因：{req.reason or '（未说明）'}"
                f"\n  可用技能：{', '.join(skills[:30]) or '无'}"
                f"\n  可用属性：{', '.join(attrs) or '无'}"
            )

        retry_valid: List[CheckRequest] = []
        used_fallback = False
        prompt_msgs = [
            {
                "role": "system",
                "content": (
                    f"【检定自动重新裁定】你是 {ruleset.name}（{ruleset.gm_title}）规则裁判。"
                    "先前的检定请求因技能/属性不在合法词表中被拦截，严禁跳过该检定！"
                    "请从角色合法技能或属性中为每项被拦截检定重新选择最贴切的一项，"
                    "先一句话说明修正，再单独一行输出 <<<STATE>>> 和仅含 check_requests 数组的 JSON。"
                ),
            },
            {
                "role": "user",
                "content": "以下检定被拦截，请重新裁定：\n" + "\n".join(lines),
            },
        ]
        try:
            raw_text = self.client.chat_completion(prompt_msgs, temperature=0.2)
            _, patch_dict = split_dm_output(raw_text or "")
            raw_reqs = patch_dict.get("check_requests")
            if isinstance(raw_reqs, list) and raw_reqs:
                parsed_reqs: List[CheckRequest] = []
                for item in raw_reqs:
                    if isinstance(item, dict):
                        try:
                            parsed_reqs.append(CheckRequest(**item))
                        except Exception:
                            continue
                if parsed_reqs:
                    retry_patch = SessionPatch(check_requests=parsed_reqs)
                    retry_rep = self.pipeline.validator.validate_patch(
                        self.state, retry_patch, parsed_input=parsed_input
                    )
                    retry_valid = list(retry_rep.valid_checks)
        except Exception:
            retry_valid = []

        if not retry_valid:
            used_fallback = True
            retry_valid = [self._synthesize_fallback_check(r) for r in rejected_checks]

        base_patch.check_requests = list(base_patch.check_requests) + retry_valid
        summary = "、".join(f"{r.actor}·{r.target or r.kind}" for r in retry_valid)
        origin_tag = "确定性属性兜底" if used_fallback else "模型规范重裁"
        note = self.add_system_note(
            f"自动重裁（{origin_tag}）｜原检定技能无效，已修正为：{summary}"
        )
        return base_patch, [note]

    def _assemble_dm_context(
        self,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Tuple[List[Dict[str, str]], ContextInspectionReport]:
        """汇聚各路输入并执行上下文预算控制与健康检查（报告已脱敏）。"""
        messages, report = self.pipeline.context_manager.build_dm_context(
            self.state, parsed_input=parsed_input
        )
        self.state.last_context_report = report.to_public_dict()
        return messages, report

    def inspect_context(self, query: str = "") -> Dict[str, Any]:
        """即时运行上下文检查器并返回脱敏报告字典（不调用 LLM）。"""
        report = self.pipeline.context_manager.inspect(self.state, query=query)
        return report.to_public_dict()

    def _validate_and_apply_patch(
        self,
        patch: SessionPatch,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Tuple[SessionPatch, ValidationReport, List[ChatMessage]]:
        """经状态变更校验器净化 DM 候选补丁后，再确定性写入正式世界状态。"""
        if self._is_readonly_ooc(parsed_input):
            # 只读 OOC 咨询绝不改动任何世界状态、变量、检定或资产
            clean_patch = SessionPatch(narration=patch.narration)
            return clean_patch, ValidationReport(), []

        vrep = self.pipeline.validator.validate_patch(
            self.state, patch, parsed_input=parsed_input
        )
        self.state.last_validation_report = vrep.to_public_dict()
        validated_patch = SessionPatch(
            narration=patch.narration,
            state_changes=vrep.valid_state_changes,
            sheet_changes=vrep.valid_sheet_changes,
            check_requests=vrep.valid_checks,
            suggested_actions=patch.suggested_actions,
            scene=vrep.valid_scene,
            wiki_notes=patch.wiki_notes,
            adversary_updates=vrep.valid_adversary_updates,
            asset_updates=vrep.valid_asset_updates,
            time_advance_minutes=patch.time_advance_minutes,
        )
        sys_msgs = self._apply_patch_meta(validated_patch)
        if vrep.issues:
            note_meta: Dict[str, Any] = {"validation": vrep.to_public_dict()}
            if self._is_any_ooc(parsed_input):
                note_meta["ooc"] = True
            note = self.add_system_note(
                "状态校验｜" + "；".join(vrep.summary_lines()),
                meta=note_meta,
            )
            sys_msgs.append(note)
        return validated_patch, vrep, sys_msgs

    def _stream_dm_raw(
        self,
        messages: Optional[List[Dict[str, str]]] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Iterator[Dict[str, Any]]:
        """流式调用 DM 产出旁白消息与候选 SessionPatch（不直接写世界状态）。"""
        if self._is_any_ooc(parsed_input):
            msg_meta: Dict[str, Any] = {"ooc": True, "intent": parsed_input.intent}  # type: ignore[union-attr]
        else:
            msg_meta = {"present": self._present_characters()}
        msg = ChatMessage(name="DM", kind="dm", content="", meta=msg_meta)
        yield {"type": "message_start", "id": msg.id, "name": msg.name, "kind": msg.kind}
        patch: Optional[SessionPatch] = None
        for kind, payload in self.dm.narrate_stream(self.state, messages=messages):
            if kind == "token":
                yield {"type": "token", "id": msg.id, "text": payload}
            elif kind == "patch":
                patch = payload
        if patch is None:
            patch = SessionPatch(narration="（DM 陷入了沉思……）")
        msg.content = patch.narration
        self.state.messages.append(msg)
        yield {"type": "message", "message": msg.model_dump()}
        return patch

    def _stream_dm_turn(
        self,
        messages: Optional[List[Dict[str, str]]] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Iterator[Dict[str, Any]]:
        """兼容封装：装配上下文 -> 流式 DM -> 状态变更校验与写入。"""
        prompt_msgs = messages
        if prompt_msgs is None:
            prompt_msgs, report = self._assemble_dm_context(parsed_input=parsed_input)
            yield {"type": "context_inspected", "report": report.to_public_dict()}
        patch: Optional[SessionPatch] = None
        gen = self._stream_dm_raw(messages=prompt_msgs, parsed_input=parsed_input)
        while True:
            try:
                yield next(gen)
            except StopIteration as stop:
                patch = stop.value
                break
        if patch is None:
            patch = SessionPatch(narration="（DM 陷入了沉思……）")
        validated_patch, vrep, sys_msgs = self._validate_and_apply_patch(
            patch, parsed_input=parsed_input
        )
        if vrep.issues:
            yield {"type": "validation_report", "report": vrep.to_public_dict()}
        for sys_msg in sys_msgs:
            yield {"type": "message", "message": sys_msg.model_dump()}
        return validated_patch

    def _handle_dm_with_checks(self, allow_checks: bool = True) -> Iterator[Dict[str, Any]]:
        """执行一次 DM 流式输出 + 检定分发；若挂起玩家检定则返回 True（暂停本回合）。"""
        patch: Optional[SessionPatch] = None
        gen = self._stream_dm_turn()
        while True:
            try:
                ev = next(gen)
                yield ev
            except StopIteration as stop:
                patch = stop.value
                break

        if not allow_checks or patch is None or not patch.check_requests:
            return False

        immediate: List[CheckRequest] = []
        deferred: List[CheckRequest] = []
        for req in patch.check_requests:
            if self._is_pc_actor(req.actor) and not self.state.auto_roll:
                deferred.append(req)
            else:
                immediate.append(req)

        # 立即结算 NPC 检定或 auto_roll 玩家检定
        for req in immediate:
            result, sys_msg = self._resolve_check(req)
            yield {"type": "check_result", "result": result.model_dump()}
            yield {"type": "message", "message": sys_msg.model_dump()}

        # 挂起需玩家手动掷骰的检定并暂停本回合
        if deferred:
            self.state.pending_checks.extend(deferred)
            yield {"type": "check_required", "checks": [c.model_dump() for c in deferred]}
            return True

        # 仅立即结算且无挂起时：触发最多 1 次 DM 后续演绎
        if immediate:
            gen2 = self._stream_dm_turn()
            while True:
                try:
                    yield next(gen2)
                except StopIteration:
                    break
        return False

    # -------------------- 同伴流式发言 --------------------
    def _stream_single_character(self, card: CharacterCard) -> Iterator[Dict[str, Any]]:
        msg = ChatMessage(
            name=card.name,
            kind="character",
            content="",
            meta={"present": self._present_characters()},
        )
        yield {"type": "message_start", "id": msg.id, "name": msg.name, "kind": msg.kind}
        final_text = ""
        for kind, payload in self.character_agent.act_stream(self.state, card):
            if kind == "token":
                yield {"type": "token", "id": msg.id, "text": payload}
            elif kind == "text":
                final_text = payload
        msg.content = final_text
        self.state.messages.append(msg)
        yield {"type": "message", "message": msg.model_dump()}

    def _stream_characters(self) -> Iterator[Dict[str, Any]]:
        for card in self._schedule():
            yield from self._stream_single_character(card)

    # -------------------- 隐式备团（开团前大纲与基础 Wiki 查阅） --------------------
    def _default_key_wiki_pages(self) -> List[str]:
        """当模型未显式挑出重点页时，按概况/规则优先兜底选出基础查阅页。"""
        if self.state.wiki is None or not self.state.wiki.pages:
            return []
        picked: List[str] = []
        for cat in ("概况", "规则"):
            for p in self.state.wiki.pages_by_category(cat):
                if p.title not in picked:
                    picked.append(p.title)
        for p in self.state.wiki.pages:
            if len(picked) >= 4:
                break
            if p.title not in picked:
                picked.append(p.title)
        return picked[:4]

    def _prepare_campaign(self, seed_wiki: bool = False) -> Iterator[Dict[str, Any]]:
        """开团前隐式备团：补全基础世界观 Wiki、融合战役设定、生成幕后故事大纲并选定查阅页。"""
        ruleset = get_ruleset(self.state.ruleset)

        # 1. 若尚未载入任何 wiki，按显式 preset_wiki_id 或当前规则集自动加载基础预埋世界观
        if self.state.wiki is None:
            preset_id = self.state.preset_wiki_id.strip() or default_preset_for_ruleset(self.state.ruleset)
            if preset_id:
                try:
                    yield {"type": "progress", "text": f"正在加载基础世界观 Wiki（{ruleset.name}）……"}
                    self.state.wiki = build_world_wiki_from_preset(preset_id)
                    self.state.preset_wiki_id = preset_id
                    yield {
                        "type": "wiki_updated",
                        "changed": len(self.state.wiki.pages),
                        "deleted": 0,
                    }
                except Exception as e:
                    yield {"type": "progress", "text": f"基础世界观加载跳过：{e}"}

        # 2. 若开启 seed_wiki：已有基础 wiki 时做增量融合，否则从零生成
        if seed_wiki and self.wiki_agent is not None:
            seed_text = build_wiki_seed_text(
                self.state.title,
                self.state.scenario,
                self.state.characters,
                self.state.persona,
            )
            try:
                if self.state.wiki is not None and self.state.wiki.pages:
                    yield {"type": "progress", "text": "正在将战役背景与角色融入基础世界 Wiki……"}
                    self.state.wiki, changed, deleted = self.wiki_agent.update_from_text(
                        self.state.wiki, seed_text
                    )
                    yield {
                        "type": "wiki_updated",
                        "changed": len(changed),
                        "deleted": len(deleted),
                    }
                else:
                    yield {"type": "progress", "text": "正在生成初始世界 wiki……"}
                    self.state.wiki = self.wiki_agent.generate(seed_text)
                    yield {
                        "type": "wiki_updated",
                        "changed": len(self.state.wiki.pages) if self.state.wiki else 0,
                        "deleted": 0,
                    }
            except Exception as e:
                yield {"type": "progress", "text": f"初始 wiki 生成跳过：{e}"}

        # 3. 隐式生成故事大纲并确定重点查阅的 Wiki 页面（不向玩家泄露大纲内容）
        if not self.state.prep_done:
            yield {
                "type": "progress",
                "text": f"{ruleset.gm_title} 正在暗中备团（构思故事大纲与查阅世界档案）……",
            }
            messages = build_prep_messages(self.state)
            if getattr(self.state, "prep_mode", "structured") == "open_world" and messages:
                messages = [dict(m) for m in messages]
                if messages[0].get("role") == "system":
                    messages[0]["content"] = (
                        messages[0].get("content", "")
                        + "\n【开放世界局势】当前为开放世界沙盒模式，不强制三幕剧本或固定结局，"
                        "请改为输出当前局势与各势力态势简报（outline）。"
                    )
            outline = ""
            key_pages: List[str] = []
            prep_clocks: List[AdversaryClock] = []
            try:
                prep = self.client.structured_output(messages, CampaignPrep, temperature=0.6)
                outline = (prep.outline or "").strip()
                key_pages = [p.strip() for p in (prep.key_wiki_pages or []) if str(p).strip()]
                prep_clocks = [c for c in (prep.adversary_clocks or []) if c.name.strip()][:MAX_ADVERSARY_CLOCKS]
            except Exception:
                try:
                    outline = (self.client.chat_completion(messages, temperature=0.6) or "").strip()
                except Exception:
                    outline = ""

            if self.state.adversary_enabled and not self.state.adversary_clocks:
                if prep_clocks:
                    self.state.adversary_clocks = [
                        c.model_copy(update={"progress": max(0, min(c.progress, c.max_segments))})
                        for c in prep_clocks
                    ]
                else:
                    self.state.adversary_clocks = seed_adversary_clocks(
                        world_wiki=self.state.wiki,
                        scenario=self.state.scenario,
                        secrets=self.state.secrets,
                        max_clocks=2,
                    )

            if self.state.wiki is not None and self.state.wiki.pages:
                # 仅保留真实存在的页面标题，缺失时用默认概况/规则页兜底
                valid_pages: List[str] = []
                for name in key_pages:
                    found = self.state.wiki.get_page(name) or self.state.wiki.find_by_title(name)
                    if found is not None and found.title not in valid_pages:
                        valid_pages.append(found.title)
                if not valid_pages:
                    valid_pages = self._default_key_wiki_pages()
                self.state.prepared_wiki_pages = valid_pages[:5]
            else:
                self.state.prepared_wiki_pages = []

            if outline:
                self.state.dm_outline = outline
            self.state.prep_done = True

    # -------------------- 统一事件流 play()（委托 LangGraph 状态图） --------------------
    def play(self, action: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        """统一回合入口，经编译后的 LangGraph 状态图（含门禁与条件路由）流式产出 SSE 事件。

        action: {"type": "start"|"say"|"continue"|"roll"|"regenerate"|"speak"|"reopen"|"correct"|"dismiss_checks", ...}
        """
        yield from run_trpg_turn(self, action)

    # -------------------- 兼容旧版薄封装 --------------------
    def _consume_messages(self, events: Iterator[Dict[str, Any]]) -> List[ChatMessage]:
        """消费 play() 事件流，返回本轮新增的 ChatMessage 列表。"""
        before = len(self.state.messages)
        for _ in events:
            pass
        return list(self.state.messages[before:])

    def user_say(self, text: str) -> List[ChatMessage]:
        """玩家发言/行动 → DM 旁白 → 调度角色发言，返回本轮新增消息。"""
        return self._consume_messages(self.play({"type": "say", "text": text}))

    def dm_continue(self) -> List[ChatMessage]:
        """无玩家输入时 DM 继续推进（导演模式主驱动）。"""
        return self._consume_messages(self.play({"type": "continue"}))

    def character_speak(self, name: str) -> Optional[ChatMessage]:
        """manual：指定某角色立即发言。"""
        msgs = self._consume_messages(self.play({"type": "speak", "character": name}))
        return msgs[0] if msgs else None

    def regenerate_last(self) -> List[ChatMessage]:
        """重说上一条：删除末尾的 DM/角色消息后按类型重生成。"""
        return self._consume_messages(self.play({"type": "regenerate"}))

    # -------------------- 发言调度（借鉴 SillyTavern 群聊策略） --------------------
    def _find_card(self, name: str) -> Optional[CharacterCard]:
        for card in self.state.characters:
            if card.name == name:
                return card
        return None

    def _is_dead(self, card: CharacterCard) -> bool:
        """判断角色是否已死亡（variables.status 或 sheet.conditions 含“死亡”）。"""
        status_map = self.state.variables.get("status", {})
        if isinstance(status_map, dict) and "死亡" in str(status_map.get(card.name, "")):
            return True
        if card.sheet is not None and any("死亡" in c for c in card.sheet.conditions):
            return True
        return False

    def _schedule(self, parsed_input: Optional[ParsedPlayerInput] = None) -> List[CharacterCard]:
        """委托可插拔 CompanionScheduler 决定本轮发言角色列表（允许空列表自然静默）。"""
        return self.pipeline.scheduler.select_speakers(
            self.state, self.rng, parsed_input=parsed_input
        )

    # -------------------- 回合收尾：wiki 维护与滚动摘要 --------------------
    def _maybe_fold_summary(self) -> bool:
        """兼容方法：调用记忆维护器执行滚动摘要折叠。"""
        maintainer = self.pipeline.memory_maintainer
        if hasattr(maintainer, "_maybe_fold_summary"):
            return bool(maintainer._maybe_fold_summary(self))
        return False

    def _end_round_events(
        self,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Iterator[Dict[str, Any]]:
        # 只读 OOC 咨询绝不推进回合、时钟、反派时钟、轨迹或节拍器
        if self._is_readonly_ooc(parsed_input):
            return
        is_correction = parsed_input is not None and parsed_input.intent in ("correction", "ooc")
        if not is_correction:
            action_text = parsed_input.clean_text if (parsed_input and parsed_input.clean_text) else ""
            if not action_text:
                for m in reversed(self.state.messages[-6:]):
                    if m.kind == "user" and not m.meta.get("ooc"):
                        action_text = m.content
                        break
            declared_min = patch.time_advance_minutes if patch is not None else None
            minutes = infer_turn_minutes(action_text, self.state.game_clock, declared_minutes=declared_min)
            if minutes > 0:
                clk_res = advance_game_clock(
                    self.state.game_clock, minutes, reason=action_text[:40]
                )
                self.state.scene.time = clk_res["new_formatted"]
                clock_alerts: List[str] = []
                for appt in clk_res["due_appointments"]:
                    clock_alerts.append(f"预约到期「{appt['title']}」")
                for appt in clk_res["missed_appointments"]:
                    clock_alerts.append(f"错过预约「{appt['title']}」")
                for proj in clk_res["completed_projects"]:
                    clock_alerts.append(f"工程完工「{proj['title']}」")
                if clock_alerts:
                    note = self.add_system_note(
                        f"时钟事件（{clk_res['new_formatted']}）｜" + "；".join(clock_alerts)
                    )
                    yield {"type": "message", "message": note.model_dump()}

        self.pipeline.memory_maintainer.record_turn(
            self.state, patch=patch, parsed_input=parsed_input
        )
        # 推进幕后反派 / 势力耦合时钟（无活跃时钟或关闭开关时 100% 静默；OOC 修正不自动步进）
        if self.state.adversary_enabled and self.state.adversary_clocks:
            ticks = self.pipeline.adversary_engine.step_turn(
                self.state, patch=patch, parsed_input=parsed_input
            )
            milestone_ticks = [t for t in ticks if t.crossed_milestone]
            if milestone_ticks:
                pub_ticks = [t.to_public_dict() for t in milestone_ticks]
                self.state.last_adversary_ticks = pub_ticks
                for t in milestone_ticks:
                    if t.public_omen:
                        self.state.memory_entries.append(
                            MemoryEntry(
                                round_start=self.state.round,
                                round_end=self.state.round,
                                kind="event",
                                content=f"[暗流] {t.public_omen}",
                                entities=[t.display_name],
                                importance=0.8 if t.is_climax else 0.72,
                            )
                        )
                yield {"type": "adversary_tick", "ticks": pub_ticks}
        # 记录或按 OOC 修正原地调整低维可观测量延迟状态轨迹（零 LLM 调用，无剧透）
        self.pipeline.trajectory_observer.record_turn(
            self.state, patch=patch, parsed_input=parsed_input
        )
        # 推进测试特性：叙事压力 s 相变节拍器（关闭或 OOC 冻结时无副作用）
        self.pipeline.phase_pacer.step_turn(
            self.state, patch=patch, parsed_input=parsed_input
        )
        yield from self.pipeline.memory_maintainer.maintain_round(self)

    def _end_round(self) -> None:
        for _ in self._end_round_events():
            pass

    def maintain_wiki(self) -> Tuple[int, int]:
        """把最近对话与暂存 DM 笔记增量维护进 wiki，返回 (更新页数, 删除页数)。"""
        if self.wiki_agent is None or self.state.wiki is None:
            return 0, 0
        recent = self._recent_text(max_msgs=12)
        notes = "\n".join(f"- {n}" for n in self.state.pending_wiki_notes)
        text = recent + (f"\n\nDM 记录：\n{notes}" if notes else "")
        if not text.strip():
            return 0, 0
        self.state.wiki, changed, deleted = self.wiki_agent.update_from_text(
            self.state.wiki, text
        )
        self.state.pending_wiki_notes = []
        return len(changed), len(deleted)

    def _recent_text(self, max_msgs: int = 12) -> str:
        lines = []
        for msg in self.state.messages[-max_msgs:]:
            if msg.kind == "system":
                continue
            lines.append(f"{msg.name}：{msg.content}")
        return "\n".join(lines)
