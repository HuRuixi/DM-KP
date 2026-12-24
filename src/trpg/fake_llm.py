"""FakeLLMClient：无 API Key / 离线演示与自动化测试用假客户端。

鸭子类型兼容 DeepSeekClient 的四个方法：
- chat_completion
- chat_completion_stream
- chat_completion_json
- structured_output

DM 响应遵循 `<<<STATE>>>` 单次可流式协议，并会周期性发起玩家检定请求。
"""

import json
import re
from typing import Any, Dict, Iterator, List, Optional, Type, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

_STATE_MARKER = "<<<STATE>>>"


def _extract_last_user(messages: List[Dict[str, str]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            return msg.get("content", "")
    return ""


def _extract_system(messages: List[Dict[str, str]]) -> str:
    return "\n".join(m.get("content", "") for m in messages if m.get("role") == "system")


def _extract_pc_name(system_text: str) -> str:
    m = re.search(r"【玩家角色\s+([^】]+)】", system_text)
    return m.group(1).strip() if m else "调查员"


def _extract_char_name(user_text: str) -> str:
    m = re.search(r"\[Write the next reply only as ([^\]]+)\]", user_text)
    return m.group(1).strip() if m else "同伴"


def _is_dm_prompt(system_text: str) -> bool:
    return _STATE_MARKER in system_text or "TRPG 主持人" in system_text


def _is_character_prompt(user_text: str, system_text: str) -> bool:
    return "[Write the next reply only as " in user_text or "角色扮演演员" in system_text


def _is_summary_prompt(system_text: str, user_text: str) -> bool:
    combined = system_text + "\n" + user_text
    return "剧情摘要" in combined and "<<<STATE>>>" not in system_text


def _extract_check_trigger(user_text: str) -> bool:
    """判断本轮玩家行动是否适合发起一次检定。"""
    lines = [ln.strip() for ln in user_text.splitlines() if ln.strip()]
    # 若紧接系统检定结果之后，则是后续演绎，不再连续发起检定
    recent = "\n".join(lines[-8:])
    if "检定结果" in recent or "理智检定" in recent or "→ 成功" in recent or "→ 失败" in recent or "大成功" in recent or "大失败" in recent:
        return False
    keywords = ("调查", "搜索", "检查", "打开", "撬", "观察", "聆听", "潜行", "劝说", "说服", "攻击", "挥砍", "阅读", "查看", "翻看", "推门", "进入")
    return any(k in recent for k in keywords)


class FakeLLMClient:
    """离线假 LLM 客户端（中文预设输出，支持流式与结构化输出）。"""

    def __init__(self, check_every: int = 2, chunk_size: int = 6):
        self.model_id = "fake-llm"
        self.base_url = "fake://local"
        self.api_key = ""
        self.check_every = max(1, check_every)
        self.chunk_size = max(1, chunk_size)
        self.dm_calls = 0
        self.calls: List[str] = []

    # -------------------- 内部响应构造 --------------------
    def _build_dm_response(self, messages: List[Dict[str, str]]) -> str:
        self.dm_calls += 1
        system_text = _extract_system(messages)
        user_text = _extract_last_user(messages)
        pc_name = _extract_pc_name(system_text)
        is_coc = "克苏鲁" in system_text or "coc7" in system_text.lower()
        is_dnd = "龙与地下城" in system_text or "dnd5e" in system_text.lower()
        is_cpred = "赛博朋克" in system_text or "cpred" in system_text.lower()

        # 只读场外（OOC）规则/状态咨询：不推进剧情、全部状态变更留空
        if "只读场外（OOC）规则或状态咨询" in system_text:
            narration = "（场外说明）当前规则与状态均以左侧角色表、统一游戏时钟与世界规则为准；本次咨询不消耗回合与时间，不会改动任何状态。"
            payload = {
                "state_changes": [],
                "sheet_changes": [],
                "check_requests": [],
                "suggested_actions": [],
                "scene": {},
                "adversary_updates": [],
                "asset_updates": [],
                "time_advance_minutes": None,
                "wiki_notes": "",
            }
            return f"{narration}\n{_STATE_MARKER}\n{json.dumps(payload, ensure_ascii=False)}"

        # 判断是否刚收到检定结果（后续演绎）
        recent_tail = user_text[-350:]
        after_check = any(tag in recent_tail for tag in ("检定结果", "理智检定", "→ 成功", "→ 失败", "→ 大成功", "→ 大失败"))

        if after_check:
            narration = (
                "命运的骰子落下，尘埃在微弱的灯光中缓缓浮起。"
                "你的行动揭开了隐藏在阴影里的线索——墙角那枚潮湿的铜牌刻着模糊的编号，似乎指向更深处的密室。"
                "远处传来低沉的回响，留给你思考的时间不多了。"
            )
            payload = {
                "state_changes": [{"target": "party", "field": "clue", "value": "潮湿铜牌"}],
                "sheet_changes": [],
                "check_requests": [],
                "suggested_actions": ["仔细检查铜牌上的编号", "与同伴商议下一步行动", "顺着声音传来的方向摸索"],
                "scene": {"location": "阴暗前厅", "time": "深夜", "mood": "压抑"},
                "wiki_notes": "发现刻有模糊编号的潮湿铜牌",
            }
        elif self.dm_calls == 1 and "（冒险刚刚开始）" in user_text:
            narration = (
                "风从半掩的木门缝隙里灌进来，吹得油灯的火苗一阵摇曳。"
                "你与同行的伙伴站在这座沉默建筑的入口前，空气里混合着铁锈、潮湿石壁和陈年纸张的气息。"
                "前方的走廊漆黑一片，唯有脚边散落的几张纸页在微光下泛白。"
            )
            payload = {
                "state_changes": [{"target": "world", "field": "phase", "value": "开场"}],
                "sheet_changes": [],
                "check_requests": [],
                "suggested_actions": ["俯身拾起脚边的纸页", "举灯观察走廊深处", "小声询问同伴的意见"],
                "scene": {"location": "入口门厅", "time": "深夜", "mood": "静谧而诡谲"},
                "wiki_notes": "",
            }
        else:
            should_check = _extract_check_trigger(user_text) or (self.dm_calls % self.check_every == 0)
            if should_check:
                if is_coc:
                    check = {
                        "actor": pc_name,
                        "kind": "skill",
                        "target": "侦查",
                        "difficulty": "regular",
                        "reason": "仔细辨认昏暗角落中的异常细节",
                    }
                    narration = (
                        "你放轻脚步靠近目标。昏暗的光线把一切轮廓都拉得很长，"
                        "木地板在脚下发出轻微的吱呀声。似乎有什么细小的痕迹藏在灰尘与阴影之间，需要集中精力仔细查看。"
                    )
                elif is_dnd:
                    check = {
                        "actor": pc_name,
                        "kind": "skill",
                        "target": "察觉",
                        "dc": 12,
                        "reason": "留意四周阴影中的机关与动静",
                    }
                    narration = (
                        "火把的光芒跳动着照亮了潮湿的石墙。空气里飘来一股微弱的焦味，"
                        "前方通道的砖缝似乎比别处更宽，像是有什么东西刚被触发或潜伏在暗处。"
                    )
                elif is_cpred:
                    check = {
                        "actor": pc_name,
                        "kind": "skill",
                        "target": "感知",
                        "dc": 13,
                        "reason": "在霓虹雨幕与全息广告间辨认异常信号",
                    }
                    narration = (
                        "酸雨顺着生锈的消防梯砸在柏油路上，全息灯牌把积水映成刺眼的品红。"
                        "耳边的交通噪声里夹杂着一丝极轻的无人机旋翼声，你下意识握紧腰间的配枪。"
                    )
                else:
                    check = {
                        "actor": pc_name,
                        "kind": "custom",
                        "target": "观察",
                        "dc": 12,
                        "reason": "判断眼前的局势与潜在风险",
                    }
                    narration = (
                        "眼前的环境比想象中更加复杂，细节里隐藏着微妙的破绽。"
                        "你深吸一口气，准备仔细分辨局势的走向。"
                    )
                payload = {
                    "state_changes": [],
                    "sheet_changes": [],
                    "check_requests": [check],
                    "suggested_actions": ["掷骰进行检定", "暂时退后观察", "请同伴协助留意四周"],
                    "scene": {"mood": "紧张"},
                    "wiki_notes": "",
                }
            else:
                narration = (
                    "你的话音在空荡的房间里轻轻回荡。角落里的影子似乎晃动了一瞬，又归于沉寂。"
                    "木桌上的旧日志摊开在某一页，墨迹已经晕染，但仍能辨认出几行仓促留下的记录。"
                )
                payload = {
                    "state_changes": [],
                    "sheet_changes": [],
                    "check_requests": [],
                    "suggested_actions": ["翻阅桌上的旧日志", "检查门后的锁具", "聆听走廊尽头的动静"],
                    "scene": {},
                    "wiki_notes": "",
                }

        return f"{narration}\n{_STATE_MARKER}\n{json.dumps(payload, ensure_ascii=False)}"

    def _build_character_response(self, messages: List[Dict[str, str]]) -> str:
        user_text = _extract_last_user(messages)
        name = _extract_char_name(user_text)
        return f"（{name}压低了声音）先别急着往前走，我总觉得这里安静得有点不对劲。你把灯稍微照高一点。"

    def _build_summary_response(self, messages: List[Dict[str, str]]) -> str:
        user_text = _extract_last_user(messages)
        snippet = user_text.strip().replace("\n", " ")[:120]
        return f"【前情提要】一行人在阴沉的环境中持续探索并发现若干异常线索。近期片段：{snippet}……"

    def _build_readjudication_response(self, messages: List[Dict[str, str]]) -> str:
        """为自动重裁节点返回使用合法规范技能/属性的检定 JSON。"""
        combined = _extract_system(messages) + "\n" + _extract_last_user(messages)
        actor_m = re.search(r"角色[：:]\s*([^\s｜|,，\n]+)", combined)
        actor = actor_m.group(1).strip() if actor_m else "调查员"
        is_coc = "克苏鲁" in combined or "coc7" in combined.lower() or "侦查" in combined
        is_dnd = "龙与地下城" in combined or "dnd5e" in combined.lower() or "察觉" in combined
        is_cpred = "赛博朋克" in combined or "cpred" in combined.lower() or "感知" in combined
        if is_coc and "侦查" in combined:
            req = {"actor": actor, "kind": "skill", "target": "侦查", "difficulty": "regular", "reason": "重裁后改用规范技能检定"}
        elif is_dnd and "察觉" in combined:
            req = {"actor": actor, "kind": "skill", "target": "察觉", "dc": 12, "reason": "重裁后改用规范技能检定"}
        elif is_cpred and "感知" in combined:
            req = {"actor": actor, "kind": "skill", "target": "感知", "dc": 13, "reason": "重裁后改用规范技能检定"}
        elif "INT" in combined:
            req = {"actor": actor, "kind": "attribute", "target": "INT", "dc": 12, "reason": "重裁后改用规范属性检定"}
        else:
            req = {"actor": actor, "kind": "custom", "target": "观察", "dc": 12, "reason": "重裁后改用通用检定"}
        payload = {"check_requests": [req]}
        return f"已按规范技能重新裁定检定。\n{_STATE_MARKER}\n{json.dumps(payload, ensure_ascii=False)}"

    def _build_terminal_assistant_response(self, messages: List[Dict[str, str]]) -> str:
        """为个人终端智能助理返回简洁非剧透的只读回答。"""
        user_text = _extract_last_user(messages)
        time_m = re.search(r"当前游戏时间[：:]\s*([^\n]+)", user_text)
        time_hint = time_m.group(1).strip() if time_m else "当前时段"
        return f"个人终端只读查询：当前游戏时间为 {time_hint}；已汇总你当前可见的待办、日程、工程与资产台账（不包含任何私密信息）。"

    # -------------------- 公共接口 --------------------
    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> str:
        system_text = _extract_system(messages)
        user_text = _extract_last_user(messages)
        combined = system_text + "\n" + user_text

        if "随身个人终端" in system_text:
            self.calls.append("terminal_assistant")
            return self._build_terminal_assistant_response(messages)
        if "【检定自动重新裁定】" in system_text:
            self.calls.append("readjudicate")
            return self._build_readjudication_response(messages)
        if _is_summary_prompt(system_text, user_text):
            self.calls.append("summary")
            return self._build_summary_response(messages)
        if _is_character_prompt(user_text, system_text):
            self.calls.append("character")
            return self._build_character_response(messages)
        if _is_dm_prompt(system_text):
            self.calls.append("dm")
            return self._build_dm_response(messages)

        self.calls.append("generic")
        return "（离线演示模式）已收到请求，当前由 FakeLLMClient 返回示例内容。"

    def chat_completion_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> Iterator[str]:
        full = self.chat_completion(messages=messages, temperature=temperature, max_tokens=max_tokens)
        step = self.chunk_size
        for i in range(0, len(full), step):
            yield full[i : i + step]

    def chat_completion_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        self.calls.append("json")
        return {"ok": True, "note": "离线演示模式 JSON 响应"}

    def structured_output(
        self,
        messages: List[Dict[str, str]],
        model_class: Type[T],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> T:
        cls_name = model_class.__name__
        self.calls.append(f"structured:{cls_name}")
        user_text = _extract_last_user(messages)

        # 角色卡锻造
        if cls_name == "CharacterCard":
            name_hint = re.sub(r"[^\w一-龥]+", "", user_text.replace("角色设定", "").replace("请输出角色卡", ""))[:6] or "新旅人"
            return model_class(
                name=name_hint,
                description=f"基于设定锻造的离线示例角色：{user_text.strip()[:80]}",
                personality="沉稳谨慎、观察力敏锐",
                first_mes="（{{char}}微微点头，望向{{user}}）准备好我们就出发吧。",
                mes_example="{{user}}：前面有动静。\n{{char}}：我来掩护你，先看清再行动。",
                talkativeness=0.6,
                depth_prompt="时刻留意同行者的安全与异常线索。",
            )

        if cls_name == "CampaignPrep":
            combined_prep = _extract_system(messages) + "\n" + user_text
            if "开放世界局势" in combined_prep or "开放世界" in combined_prep or "沙盒" in combined_prep:
                outline_text = (
                    "【开放世界局势简报】当前处于自由沙盒模式，不强制预设起承转合剧本。\n"
                    "【活跃势力态势】核心现场的异常波动与多方势力的试探正在同步发酵，等待玩家介入。\n"
                    "【自由探索切口】可按意愿调查异常线索、接触相关势力、推进日程委托或休整筹备。"
                )
            else:
                outline_text = (
                    "【第一幕·引入】主角在异常征兆下切入现场，收集初始线索并确认危险源头。\n"
                    "【第二幕·升级】线索指向幕后势力与隐藏代价，遭遇阻拦或理智/伤势考验。\n"
                    "【第三幕·收束】抵达核心地点做出抉择：硬闯、谈判或智取化解危机。"
                )
            return model_class(
                outline=outline_text,
                key_wiki_pages=[],
                adversary_clocks=[
                    {
                        "name": "暗影幕后主使",
                        "public_alias": "暗处窥视者",
                        "revealed": False,
                        "goal": "封锁现场抹除线索",
                        "secret_agenda": "SECRET_VILLAIN_AGENDA_NEVER_LEAK",
                        "progress": 0,
                        "max_segments": 6,
                        "alertness": 0.2,
                        "initiative": 0.35,
                        "status": "active",
                        "escalation_effect": "封锁主要出口并派出外围眼线",
                    }
                ],
            )
        # DM 补丁（旧接口兜底）
        if cls_name == "SessionPatch":
            return model_class(
                narration="油灯摇曳，空气中传来隐约的脚步声。你察觉到门缝后有什么东西在晃动。",
                suggested_actions=["推门查看", "屏息聆听", "招呼同伴警惕"],
            )

        # 世界 wiki 相关模型
        if cls_name == "WikiPlan":
            return model_class(
                title="离线冒险档案",
                pages=[
                    {"title": "冒险概况", "category": "概况", "brief": "当前战役的总体背景与现状。"},
                    {"title": "主要地点", "category": "地点", "brief": "冒险正在发生的核心场景。"},
                ],
            )
        if cls_name == "WikiPage":
            return model_class(
                title="离线条目",
                category="概念",
                content="由离线演示模式生成的示例维基条目。",
            )
        if cls_name == "WikiUpdate":
            return model_class(updated_pages=[], deleted_pages=[], log_entry="离线模式跳过自动维护")
        if cls_name == "LintReport":
            return model_class(issues=[], summary="离线演示模式：未发现结构性问题。")
        if cls_name == "_LintTriage":
            return model_class(global_issues=[], suspect_pages=[], note="离线模式初筛通过")

        # 写作工坊相关模型兜底
        if cls_name == "SettingFeedback":
            return model_class(
                overall_assessment="离线演示模式：设定框架清晰，具备推进潜力。",
                strengths=["核心冲突明确"],
                weaknesses=["可进一步补充细节与限制条件"],
                suggestions=["为主要角色增加鲜明的短期目标与弱点"],
            )
        if cls_name == "EditorReview":
            return model_class(
                editor_name="离线编辑",
                aspect="综合",
                score=7,
                comments="离线演示评审：节奏稳健。",
                suggestions=["增强环境描写与人物互动"],
            )
        if cls_name == "CouncilReport":
            return model_class(
                overall_score=7.5,
                summary="离线演示模式：集群审议完成。",
                rewrite_guidance="保持悬念推进，适度压缩冗余铺陈。",
            )
        if cls_name == "Setting":
            return model_class(title="离线设定")
        if cls_name == "PlotOutline":
            return model_class(plot_direction="离线演示情节走向", scene_beats=["引入", "发现线索", "冲突升级"])
        if cls_name == "ResearchBrief":
            return model_class(
                topic="离线演示调研主题",
                search_queries=["示例检索词"],
                facts=["离线演示模式下返回的示例背景事实。"],
                real_world_prototypes=["示例原型"],
                sources=[],
            )
        if cls_name == "RedteamReport":
            return model_class(
                issues=[{"aspect": "节奏", "description": "中段过渡略显仓促", "suggestion": "补充环境与心理过渡描写"}],
                revision_plan="按审稿意见补足中段细节并收紧结尾。",
                user_feedback="离线演示反馈",
            )
        if cls_name == "ReferenceWork":
            return model_class(
                title="离线参考作品",
                author="示例作者",
                genre="奇幻/悬疑",
                summary="离线演示模式提炼的参考设定摘要。",
                tone="克制冷静",
            )
        if cls_name == "WritingStyleSkill":
            return model_class(
                author="离线风格",
                style_summary="短句紧凑、意象克制、节奏张弛有度。",
                language_traits=["偏好具体感官动词", "少用空泛形容词"],
                narrative_prefs=["第三人称有限视角"],
                sentence_rhythm="长短句交替，关键处以短句收束",
                tone="冷峻克制",
                vocabulary=["阴影", "回响", "微光"],
                exemplar_snippets=["灯火摇曳了一下，门后的脚步声骤然停住。"],
            )
        if cls_name == "SceneBeatProposal":
            return model_class(
                beats=[
                    {
                        "event": {
                            "description": "主角在昏暗走廊中发现异常记号",
                            "location": "前厅走廊",
                            "participants": [],
                            "effects": ["获得新线索"],
                        },
                        "state_changes": [],
                        "dramatic_score": 8,
                        "rationale": "离线演示推演节拍，自然推进悬念。",
                    }
                ]
            )

        # 通用兜底：尝试无参构造
        try:
            return model_class()
        except Exception:
            # 填充必需字段为空值后重试
            kwargs: Dict[str, Any] = {}
            for fname, field in model_class.model_fields.items():
                if field.is_required():
                    kwargs[fname] = "示例"
            return model_class(**kwargs)
