"""TRPG 会话编排：play() 事件流、检定挂起/结算、角色表补丁、撤销快照、摘要折叠与 wiki 维护。"""

import json
import random
from typing import Any, Dict, Iterator, List, Optional, Tuple

from writing_assistant import DeepSeekClient, WorldWikiAgent

from .character_agent import CharacterAgent
from .dm_agent import DMAgent
from .models import (
    CampaignPrep,
    CharacterCard,
    CharacterSheet,
    ChatMessage,
    CheckRequest,
    CheckResult,
    Persona,
    SessionPatch,
    SessionState,
    SheetChange,
)
from .preset_wikis import build_world_wiki_from_preset, default_preset_for_ruleset
from .prompts import _substitute, build_prep_messages, build_summary_messages
from .rules import get_ruleset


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
    ):
        self.state = state
        self.client = client
        self.dm = DMAgent(client)
        self.character_agent = CharacterAgent(client)
        self.wiki_agent = wiki_agent  # 增量维护用；为 None 时跳过自动维护
        self.rng = rng or random.Random()

    # -------------------- 消息与公开状态 --------------------
    def _append(self, name: str, kind: str, content: str, meta: Optional[Dict[str, Any]] = None) -> ChatMessage:
        msg = ChatMessage(name=name, kind=kind, content=content, meta=meta or {})
        self.state.messages.append(msg)
        return msg

    def add_system_note(self, content: str, meta: Optional[Dict[str, Any]] = None) -> ChatMessage:
        """添加系统消息（检定结果、状态变更通知），DM 下轮可见。"""
        return self._append("系统", "system", content, meta=meta)

    def _public_state(self) -> Dict[str, Any]:
        """导出可安全下发给前端的会话状态（剥离 secrets、dm_outline 与 turn_snapshots）。"""
        data = self.state.model_dump()
        data.pop("secrets", None)
        data.pop("dm_outline", None)
        data.pop("turn_snapshots", None)
        return data

    def _event_state(self) -> Dict[str, Any]:
        return {"type": "state", "state": self._public_state()}

    # -------------------- 撤销快照 --------------------
    def _save_snapshot(self) -> None:
        """保存当前状态快照（不含 turn_snapshots 防止指数膨胀）。"""
        snap = {
            "message_count": len(self.state.messages),
            "state_json": self.state.model_dump_json(exclude={"turn_snapshots"}),
        }
        self.state.turn_snapshots.append(snap)
        if len(self.state.turn_snapshots) > self.MAX_TURN_SNAPSHOTS:
            self.state.turn_snapshots = self.state.turn_snapshots[-self.MAX_TURN_SNAPSHOTS :]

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
        # 原地更新 self.state 保证外部持有的引用一致
        for field_name in SessionState.model_fields:
            if field_name in ("messages", "wiki", "turn_snapshots"):
                continue
            setattr(self.state, field_name, getattr(restored, field_name))
        self.state.turn_snapshots = remaining_snaps
        self.state.messages = kept_messages
        self.state.wiki = wiki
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
        for change in patch.state_changes:
            if not change.target.strip() or not change.field.strip():
                continue
            if change.field == "variable":
                self.state.variables[change.target] = change.value
            else:
                slot = self.state.variables.setdefault(change.field, {})
                if not isinstance(slot, dict):
                    slot = {}
                    self.state.variables[change.field] = slot
                slot[change.target] = change.value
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
        msgs += self._apply_patch_meta(patch)
        return msgs

    # -------------------- 检定结算 --------------------
    def _resolve_check(self, req: CheckRequest) -> Tuple[CheckResult, ChatMessage]:
        ruleset = get_ruleset(self.state.ruleset)
        sheet = self._find_sheet(req.actor)
        result = ruleset.resolve(req, sheet, rng=self.rng)
        msg = self.add_system_note(
            f"检定结果｜{result.detail}",
            meta={"check": result.model_dump()},
        )
        return result, msg

    def _stream_dm_turn(self) -> Iterator[Dict[str, Any]]:
        """内部辅助：流式调用 DM，产出 message_start / token* / message，并返回最后的 SessionPatch。"""
        msg = ChatMessage(name="DM", kind="dm", content="")
        yield {"type": "message_start", "id": msg.id, "name": msg.name, "kind": msg.kind}
        patch: Optional[SessionPatch] = None
        for kind, payload in self.dm.narrate_stream(self.state):
            if kind == "token":
                yield {"type": "token", "id": msg.id, "text": payload}
            elif kind == "patch":
                patch = payload
        if patch is None:
            patch = SessionPatch(narration="（DM 陷入了沉思……）")
        msg.content = patch.narration
        self.state.messages.append(msg)
        yield {"type": "message", "message": msg.model_dump()}
        for sys_msg in self._apply_patch_meta(patch):
            yield {"type": "message", "message": sys_msg.model_dump()}
        return patch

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
    def _stream_characters(self) -> Iterator[Dict[str, Any]]:
        for card in self._schedule():
            msg = ChatMessage(name=card.name, kind="character", content="")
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
            outline = ""
            key_pages: List[str] = []
            try:
                prep = self.client.structured_output(messages, CampaignPrep, temperature=0.6)
                outline = (prep.outline or "").strip()
                key_pages = [p.strip() for p in (prep.key_wiki_pages or []) if str(p).strip()]
            except Exception:
                try:
                    outline = (self.client.chat_completion(messages, temperature=0.6) or "").strip()
                except Exception:
                    outline = ""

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

    # -------------------- 统一事件流 play() --------------------
    def play(self, action: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        """统一回合入口，产出 SSE 兼容事件字典流。

        action: {"type": "start"|"say"|"continue"|"roll"|"regenerate"|"speak", ...}
        """
        act_type = (action or {}).get("type", "").strip().lower()

        if act_type == "start":
            self._save_snapshot()
            seed_wiki = bool(action.get("seed_wiki", False))
            yield from self._prepare_campaign(seed_wiki=seed_wiki)

            # 同伴开场白
            user_name = self.state.persona.name
            for card in self.state.characters:
                if card.first_mes.strip():
                    content = _substitute(card.first_mes.strip(), card.name, user_name)
                    msg = self._append(card.name, "character", content)
                    yield {"type": "message", "message": msg.model_dump()}

            gen = self._handle_dm_with_checks(allow_checks=True)
            while True:
                try:
                    yield next(gen)
                except StopIteration:
                    break
            yield self._event_state()
            yield {"type": "done"}
            return

        if act_type == "say":
            text = str(action.get("text", "")).strip()
            if not text:
                yield {"type": "error", "message": "行动内容不能为空"}
                yield {"type": "done"}
                return
            self._save_snapshot()
            speaker = self.state.persona.name if self.state.mode == "扮演" else "导演"
            user_msg = self._append(speaker, "user", text)
            yield {"type": "message", "message": user_msg.model_dump()}

            paused = False
            gen = self._handle_dm_with_checks(allow_checks=True)
            while True:
                try:
                    yield next(gen)
                except StopIteration as stop:
                    paused = bool(stop.value)
                    break

            if not paused:
                yield from self._stream_characters()
                yield from self._end_round_events()

            yield self._event_state()
            yield {"type": "done"}
            return

        if act_type == "continue":
            self._save_snapshot()
            paused = False
            gen = self._handle_dm_with_checks(allow_checks=True)
            while True:
                try:
                    yield next(gen)
                except StopIteration as stop:
                    paused = bool(stop.value)
                    break

            if not paused:
                yield from self._stream_characters()
                yield from self._end_round_events()

            yield self._event_state()
            yield {"type": "done"}
            return

        if act_type == "roll":
            check_ids = action.get("check_ids")
            if check_ids:
                wanted = set(check_ids)
                targets = [c for c in self.state.pending_checks if c.id in wanted]
            else:
                targets = list(self.state.pending_checks)

            if not targets:
                yield {"type": "error", "message": "当前没有待结算的检定"}
                yield self._event_state()
                yield {"type": "done"}
                return

            self._save_snapshot()
            resolved_ids = {c.id for c in targets}
            self.state.pending_checks = [
                c for c in self.state.pending_checks if c.id not in resolved_ids
            ]

            for req in targets:
                result, sys_msg = self._resolve_check(req)
                yield {"type": "check_result", "result": result.model_dump()}
                yield {"type": "message", "message": sys_msg.model_dump()}

            # 全部待检定清空后触发 1 次 DM 后续演绎 + 同伴发言 + 回合结束
            if not self.state.pending_checks:
                gen = self._handle_dm_with_checks(allow_checks=False)
                while True:
                    try:
                        yield next(gen)
                    except StopIteration:
                        break
                yield from self._stream_characters()
                yield from self._end_round_events()

            yield self._event_state()
            yield {"type": "done"}
            return

        if act_type == "speak":
            char_name = str(action.get("character", "")).strip()
            card = self._find_card(char_name)
            if card is None:
                yield {"type": "error", "message": f"未找到角色：{char_name}"}
                yield self._event_state()
                yield {"type": "done"}
                return
            if self._is_dead(card):
                yield {"type": "error", "message": f"角色「{char_name}」已死亡，无法发言"}
                yield self._event_state()
                yield {"type": "done"}
                return
            msg = ChatMessage(name=card.name, kind="character", content="")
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
            yield self._event_state()
            yield {"type": "done"}
            return

        if act_type == "regenerate":
            if not self.state.messages:
                yield self._event_state()
                yield {"type": "done"}
                return
            last = self.state.messages[-1]
            if last.kind == "dm":
                self._save_snapshot()
                self.state.messages.pop()
                gen = self._stream_dm_turn()
                while True:
                    try:
                        yield next(gen)
                    except StopIteration:
                        break
            elif last.kind == "character":
                card = self._find_card(last.name)
                if card is not None:
                    self._save_snapshot()
                    self.state.messages.pop()
                    msg = ChatMessage(name=card.name, kind="character", content="")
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
            yield self._event_state()
            yield {"type": "done"}
            return

        yield {"type": "error", "message": f"未知动作类型：{act_type!r}"}
        yield {"type": "done"}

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

    def _schedule(self) -> List[CharacterCard]:
        """决定本轮发言的角色列表（排除静音与死亡角色）。"""
        active = [
            c
            for c in self.state.characters
            if c.name not in self.state.muted and not self._is_dead(c)
        ]
        if not active:
            return []
        strategy = self.state.speaker_strategy

        if strategy == "list":
            return active[: self.MAX_SPEAKERS_PER_ROUND]

        if strategy == "pooled":
            recent = {
                m.name
                for m in self.state.messages[-len(active) :]
                if m.kind == "character"
            }
            pool = [c for c in active if c.name not in recent] or active
            return [self.rng.choice(pool)]

        # natural：点名（最近消息文本含角色名）> talkativeness 掷骰 > 兜底随机 1 人
        last_text = " ".join(m.content for m in self.state.messages[-3:])
        speakers = [c for c in active if c.name and c.name in last_text]
        for c in active:
            if c not in speakers and self.rng.random() < c.talkativeness:
                speakers.append(c)
        if not speakers:
            speakers = [self.rng.choice(active)]
        return speakers[: self.MAX_SPEAKERS_PER_ROUND]

    # -------------------- 回合收尾：wiki 维护与滚动摘要 --------------------
    def _maybe_fold_summary(self) -> bool:
        """未摘要历史超过 SUMMARY_FOLD_THRESHOLD 字时折叠旧消息到 state.summary。"""
        upto = max(0, min(self.state.summary_upto, len(self.state.messages)))
        unsummarized = self.state.messages[upto:]
        total_chars = sum(len(m.content) for m in unsummarized)
        if total_chars <= self.SUMMARY_FOLD_THRESHOLD:
            return False
        if len(unsummarized) <= self.SUMMARY_KEEP_RECENT:
            return False
        cut = len(self.state.messages) - self.SUMMARY_KEEP_RECENT
        to_fold = self.state.messages[upto:cut]
        if not to_fold:
            return False
        try:
            prompt = build_summary_messages(self.state.summary, to_fold)
            new_summary = self.client.chat_completion(messages=prompt, temperature=0.3).strip()
            if new_summary:
                self.state.summary = new_summary
                self.state.summary_upto = cut
                return True
        except Exception:
            return False
        return False

    def _end_round_events(self) -> Iterator[Dict[str, Any]]:
        self.state.round += 1
        interval = max(1, self.state.wiki_maintain_interval)
        if (
            self.wiki_agent is not None
            and self.state.wiki is not None
            and self.state.round % interval == 0
        ):
            changed, deleted = self.maintain_wiki()
            if changed or deleted:
                yield {"type": "wiki_updated", "changed": changed, "deleted": deleted}

        if self._maybe_fold_summary():
            yield {"type": "progress", "text": "已将较早对话折叠进剧情摘要。"}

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
