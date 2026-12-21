"""TRPG Agent —— 与写作助理并行的桌面角色扮演多智能体系统（Streamlit 入口）。

DM Agent 主持旁白并产出状态补丁；多个角色 Agent 依角色卡扮演；
世界wiki 记忆故事设定与人物/地点状态，随回合增量演进。
"""

import os
import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from writing_assistant import (
    DeepSeekClient,
    DocumentMemory,
    WorldWiki,
    WorldWikiAgent,
    WikiPage,
    WIKI_CATEGORIES,
    WorkStore,
)
from trpg import (
    CardStore,
    CharacterCard,
    ChatMessage,
    Persona,
    SessionState,
    TRPGSession,
    TRPGStore,
    build_wiki_seed_text,
    forge_card,
    import_card,
    roll,
)
from trpg.prompts import _substitute
from ui.nasa_punk import inject_theme, module_label, telemetry_strip


# -------------------- 页面配置 --------------------
st.set_page_config(
    page_title="TRPG · GAME DECK",
    page_icon="🎲",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme()

CARD_STORE = CardStore(PROJECT_ROOT / "data" / "trpg" / "cards")
TRPG_STORE = TRPGStore(PROJECT_ROOT / "data" / "trpg" / "sessions")
WORK_STORE = WorkStore(PROJECT_ROOT / "data" / "works")  # 写作助理作品repo（wiki 互通）


# -------------------- 工具函数 --------------------
@st.cache_resource
def get_client(model_id: str, base_url: str, api_key: str):
    """缓存 LLM 客户端。"""
    return DeepSeekClient(model_id=model_id, base_url=base_url, api_key=api_key)


def get_state() -> SessionState:
    """获取当前会话状态（可能为 None）。"""
    return st.session_state.get("trpg_state")


def make_session(state: SessionState, client) -> TRPGSession:
    """由状态构建会话编排对象（wiki 维护 Agent 一并注入）。"""
    wiki_agent = WorldWikiAgent(client) if (client and state.wiki is not None) else None
    return TRPGSession(state, client, wiki_agent=wiki_agent)


def save_state() -> None:
    """持久化当前会话。"""
    state = get_state()
    if state is not None and state.session_id:
        TRPG_STORE.save_session(state)


def load_into_session(session_id: str) -> None:
    """加载会话到 session_state 并重置派生状态。"""
    state = TRPG_STORE.load_session(session_id)
    if state is None:
        st.sidebar.error("会话加载失败")
        return
    TRPG_STORE.set_active(session_id)
    st.session_state.trpg_state = state
    st.session_state.trpg_stage = "idle"
    st.rerun()


# -------------------- Session State 初始化 --------------------
if "trpg_stage" not in st.session_state:
    st.session_state.trpg_stage = "idle"  # idle | setup | card_edit | card_forge | wiki_view
if "trpg_state" not in st.session_state:
    # 启动自举：加载上次激活的会话
    _active = TRPG_STORE.active_id()
    st.session_state.trpg_state = TRPG_STORE.load_session(_active) if _active else None
if "trpg_card_draft" not in st.session_state:
    st.session_state.trpg_card_draft = None


# -------------------- 侧边栏：LLM 配置 --------------------
module_label(st.sidebar, "SYS // 全局配置")
model_id = st.sidebar.selectbox("选择模型", options=["deepseek-v4-flash", "deepseek-v4-pro"], index=0)
base_url = st.sidebar.text_input("API Base URL", value=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"))
api_key = st.sidebar.text_input("API Key", value=os.getenv("LLM_API_KEY", ""), type="password")

client = None
if api_key and api_key.startswith("sk-"):
    try:
        client = get_client(model_id=model_id, base_url=base_url, api_key=api_key)
        st.sidebar.success("✅ LLM 客户端已就绪")
    except Exception as e:
        st.sidebar.error(f"❌ 客户端初始化失败：{e}")
else:
    st.sidebar.warning("⚠️ 请输入有效的 API Key")

# -------------------- 侧边栏：会话管理 --------------------
st.sidebar.markdown("---")
module_label(st.sidebar, "SES // 冒险会话")
_sessions = TRPG_STORE.list_sessions()
_state = get_state()
_session_titles = {s["id"]: s["title"] for s in _sessions}
_session_ids = [s["id"] for s in _sessions]
_cur_idx = _session_ids.index(_state.session_id) if (_state and _state.session_id in _session_ids) else 0

_sel_session = st.sidebar.selectbox(
    "会话列表",
    options=_session_ids,
    index=_cur_idx if _session_ids else 0,
    format_func=lambda i: _session_titles.get(i, i),
    key="trpg_session_select",
    placeholder="（无会话）",
)
sc1, sc2 = st.sidebar.columns(2)
with sc1:
    if st.sidebar.button("📂 加载", use_container_width=True, disabled=not _sel_session):
        load_into_session(_sel_session)
with sc2:
    if st.sidebar.button("➕ 新冒险", use_container_width=True):
        st.session_state.trpg_stage = "setup"
        st.rerun()
if _state is not None:
    if st.sidebar.button("🗑️ 删除当前会话", use_container_width=True):
        TRPG_STORE.delete_session(_state.session_id)
        st.session_state.trpg_state = None
        st.rerun()

# -------------------- 侧边栏：角色卡库 --------------------
st.sidebar.markdown("---")
module_label(st.sidebar, "CRD // 角色卡")
_card_names = CARD_STORE.list_cards()
_sel_card = st.sidebar.selectbox("卡库", options=_card_names, key="trpg_card_select", placeholder="（空）") if _card_names else None
cc1, cc2 = st.sidebar.columns(2)
with cc1:
    if st.sidebar.button("✏️ 编辑", use_container_width=True, disabled=not _sel_card):
        st.session_state.trpg_card_draft = CARD_STORE.load(_sel_card)
        st.session_state.trpg_stage = "card_edit"
        st.rerun()
with cc2:
    if st.sidebar.button("➕ 新建", use_container_width=True, key="card_new"):
        st.session_state.trpg_card_draft = CharacterCard(name="新角色")
        st.session_state.trpg_stage = "card_edit"
        st.rerun()
if st.sidebar.button("⚡ 设定直出", use_container_width=True, disabled=(client is None),
                     help="粘贴一段角色设定，LLM 自动锻造为完整角色卡（描述/性格/开场白/示例对话），生成后可审阅修改再入库"):
    st.session_state.trpg_stage = "card_forge"
    st.rerun()

# 导入 SillyTavern 兼容角色卡 JSON（V1 平铺 / V2 / V3 / Pygmalion）
if "trpg_last_import" not in st.session_state:
    st.session_state.trpg_last_import = ""
_upload_card = st.sidebar.file_uploader(
    "📥 导入角色卡 JSON",
    type=["json"],
    help="兼容 SillyTavern 卡（V1 平铺 / V2 data.* / V3 / Pygmalion 别名）；解析后进编辑器审阅入库",
)
if _upload_card is not None and _upload_card.name != st.session_state.trpg_last_import:
    try:
        _imported = import_card(_upload_card.getvalue().decode("utf-8"))
        st.session_state.trpg_card_draft = _imported
        st.session_state.trpg_last_import = _upload_card.name
        st.session_state.trpg_stage = "card_edit"
        st.rerun()
    except ValueError as e:
        st.session_state.trpg_last_import = _upload_card.name
        st.sidebar.error(f"❌ 导入失败：{e}")
if _sel_card:
    if st.sidebar.button("🗑️ 删除该卡", use_container_width=True):
        CARD_STORE.delete(_sel_card)
        st.rerun()

# -------------------- 侧边栏：在团角色与策略 --------------------
if _state is not None:
    st.sidebar.markdown("---")
    module_label(st.sidebar, "PTY // 在团角色")
    if _state.characters:
        for card in _state.characters:
            is_muted = card.name in _state.muted
            cols = st.sidebar.columns([2, 1, 1])
            cols[0].caption(f"{'🔇' if is_muted else '🔊'} {card.name}（{card.talkativeness:.1f}）")
            if cols[1].button("发言", key=f"speak_{card.name}", disabled=(client is None or is_muted)):
                session = make_session(_state, client)
                try:
                    with st.spinner(f"{card.name} 正在发言..."):
                        session.character_speak(card.name)
                    save_state()
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 发言失败：{e}")
            if cols[2].button("🔇" if not is_muted else "🔊", key=f"mute_{card.name}"):
                if is_muted:
                    _state.muted.remove(card.name)
                else:
                    _state.muted.append(card.name)
                save_state()
                st.rerun()
    else:
        st.sidebar.caption("暂无在团角色")

    _strategy = st.sidebar.selectbox(
        "发言调度",
        options=["natural", "list", "pooled"],
        index=["natural", "list", "pooled"].index(_state.speaker_strategy),
        help="natural：点名>积极性掷骰>兜底随机；list：全员轮序；pooled：圆桌轮转",
    )
    if _strategy != _state.speaker_strategy:
        _state.speaker_strategy = _strategy
        save_state()
    _interval = st.sidebar.slider("wiki 维护间隔（回合）", 1, 10, _state.wiki_maintain_interval)
    if _interval != _state.wiki_maintain_interval:
        _state.wiki_maintain_interval = _interval
        save_state()

    if _state.wiki is not None:
        _stats = _state.wiki.stats()
        st.sidebar.caption(f"📖 wiki：{_stats['pages']}页 v{_stats['version']}｜待记录笔记 {len(_state.pending_wiki_notes)} 条")
        if st.sidebar.button("🔍 wiki 检查", use_container_width=True, help="浏览世界wiki各页面（设定/角色/地点状态），并可人工修订正文"):
            st.session_state.trpg_stage = "wiki_view"
            st.rerun()
        # 方向2：会话 wiki 沉淀为作品repo 的作品（跑团产出转为创作素材）
        with st.sidebar.expander("💾 沉淀 wiki 到作品repo"):
            _dep_mode = st.radio("方式", options=["新建作品", "覆盖已有作品"], horizontal=True, key="deposit_mode")
            _dep_target = ""
            if _dep_mode == "覆盖已有作品":
                _dep_works = WORK_STORE.list_works()
                _dep_titles = {w["id"]: w["title"] for w in _dep_works}
                _dep_target = st.selectbox(
                    "目标作品（其 wiki 将被本冒险 wiki 覆盖）",
                    options=[w["id"] for w in _dep_works],
                    format_func=lambda i: _dep_titles.get(i, i),
                    key="deposit_target",
                )
            if st.button("💾 执行沉淀", use_container_width=True, key="deposit_run"):
                try:
                    if _dep_mode == "新建作品":
                        _dep_id = WORK_STORE.create_work(_state.title)
                        _dep_mem = DocumentMemory(document_text=_state.scenario)
                        _dep_mem.metadata["title"] = _state.title
                    else:
                        if not _dep_target:
                            st.warning("作品repo 中没有可覆盖的作品。")
                            st.stop()
                        _dep_id = _dep_target
                        _, _dep_mem = WORK_STORE.load_work(_dep_id)
                    _dep_mem.world_wiki = _state.wiki
                    WORK_STORE.save_work(_dep_id, _dep_mem)
                    st.sidebar.success(f"✅ 已沉淀到作品repo：{_dep_id}")
                except Exception as e:
                    st.sidebar.error(f"❌ 沉淀失败：{e}")


# -------------------- 遥测条 --------------------
telemetry_strip(st, [
    ("模型 MODEL", model_id, "ok" if client else "warn"),
    ("LLM 链路 LINK", "ONLINE" if client else "OFFLINE", "ok" if client else "off"),
    ("会话 SESSION", _state.title[:12] if _state else "STANDBY", "ok" if _state else "off"),
    ("模式 MODE", _state.mode if _state else "—", "ok" if _state else "off"),
    ("回合 ROUND", str(_state.round) if _state else "0", "ok" if _state else "off"),
])


# -------------------- 新冒险：setup 阶段 --------------------
if st.session_state.trpg_stage == "setup":
    st.subheader("➕ 开启新冒险")
    with st.container(border=True):
        new_title = st.text_input("冒险标题", placeholder="如：雾都残响", key="setup_title")
        new_mode = st.radio("模式", options=["扮演", "导演"], horizontal=True,
                            help="扮演：你有一个角色并扮演之；导演：全员 Agent，你旁观或介入")
        new_scenario = st.text_area("战役场景", height=150, key="setup_scenario",
                                    placeholder="时代背景、开局处境、核心冲突……")
        new_persona_name = ""
        new_persona_desc = ""
        if new_mode == "扮演":
            new_persona_name = st.text_input("你的角色名", value="玩家", key="setup_persona_name")
            new_persona_desc = st.text_area("你的角色设定", height=80, key="setup_persona_desc")
        picked = st.multiselect("选择在团角色（来自卡库）", options=CARD_STORE.list_cards(), key="setup_cards")
        new_wiki = st.checkbox("为本冒险创建世界wiki（开团即按战役与角色卡生成，随回合演进）", value=True, key="setup_wiki")
        wiki_source = "生成"
        import_work_id = ""
        if new_wiki:
            wiki_source = st.radio(
                "初始 wiki 来源",
                options=["生成", "导入"],
                format_func=lambda x: "按战役与角色卡生成" if x == "生成" else "从作品repo 导入",
                horizontal=True,
                key="setup_wiki_src",
            )
            if wiki_source == "导入":
                _works = WORK_STORE.list_works()
                _work_titles = {w["id"]: w["title"] for w in _works}
                import_work_id = st.selectbox(
                    "选择作品（其 wiki 将作为初始 wiki 拷入本冒险，冒险内独立演进不回写）",
                    options=[w["id"] for w in _works],
                    format_func=lambda i: _work_titles.get(i, i),
                    key="setup_import_work",
                )

        col1, col2 = st.columns(2)
        with col1:
            if st.button("🎲 开团", type="primary", use_container_width=True):
                if not new_title.strip():
                    st.warning("请输入冒险标题。")
                else:
                    cards = [CARD_STORE.load(n) for n in picked]
                    cards = [c for c in cards if c is not None]
                    state = SessionState(
                        title=new_title.strip(),
                        scenario=new_scenario.strip(),
                        mode=new_mode,
                        persona=Persona(name=new_persona_name.strip() or "玩家", description=new_persona_desc.strip()),
                        characters=cards,
                    )
                    if new_wiki:
                        state.wiki = None
                        if wiki_source == "导入" and import_work_id:
                            # 方向1：从作品repo 导入 wiki 作为初始 wiki（拷贝独立演进）
                            _, _mem = WORK_STORE.load_work(import_work_id)
                            if _mem.world_wiki is not None:
                                state.wiki = _mem.world_wiki
                            else:
                                st.warning("该作品没有 wiki，已回退为基础 wiki。")
                        if state.wiki is None and wiki_source == "生成":
                            seed_text = build_wiki_seed_text(new_title.strip(), new_scenario.strip(), cards, state.persona)
                            if client is not None:
                                try:
                                    with st.spinner("📖 正在按战役背景与角色卡生成初始 wiki..."):
                                        state.wiki = WorldWikiAgent(client).generate(seed_text)
                                except Exception as e:
                                    st.warning(f"⚠️ 初始 wiki 生成失败（{e}），已回退为基础 wiki。")
                        if state.wiki is None:
                            # 回退：无 LLM/导入失败时的基础 wiki（概况页 + 场景）
                            state.wiki = WorldWiki(title=new_title.strip())
                            state.wiki.upsert_page(WikiPage(
                                title=new_title.strip(), category="概况",
                                content=new_scenario.strip() or "（冒险开局）",
                            ))
                        state.wiki.log_entry("ingest | 开团创建")
                    session_id = TRPG_STORE.create_session(state)
                    state.session_id = session_id
                    # 角色开场白（ST first_mes 机制：作为各角色首条消息）
                    for card in cards:
                        if card.first_mes.strip():
                            state.messages.append(ChatMessage(
                                name=card.name, kind="character",
                                content=_substitute(card.first_mes.strip(), card.name, state.persona.name),
                            ))
                    st.session_state.trpg_state = state
                    save_state()
                    st.session_state.trpg_stage = "idle"
                    st.rerun()
        with col2:
            if st.button("❌ 取消", use_container_width=True):
                st.session_state.trpg_stage = "idle"
                st.rerun()


# -------------------- 设定直出：card_forge 阶段 --------------------
if st.session_state.trpg_stage == "card_forge":
    st.subheader("⚡ 设定直出角色卡")
    st.caption("粘贴一段角色设定（外貌/背景/能力/性格……越具体越好），LLM 将锻造为完整角色卡；生成后进入编辑器审阅，确认后入库。")
    forge_text = st.text_area(
        "角色设定",
        height=220,
        key="forge_setting",
        placeholder="如：林朔，雾都下城区的拾荒者，沉默寡言但观察力极强；右臂在雾灾中异化为半雾化状态，能短暂穿过实体……",
    )
    fcol1, fcol2 = st.columns(2)
    with fcol1:
        if st.button("⚡ 开始锻造", type="primary", use_container_width=True, disabled=(client is None)):
            if not forge_text.strip():
                st.warning("请先填写角色设定。")
            else:
                try:
                    with st.spinner("⚡ 正在锻造角色卡..."):
                        card = forge_card(client, forge_text.strip())
                    st.session_state.trpg_card_draft = card
                    st.session_state.trpg_stage = "card_edit"
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 锻造失败：{e}")
    with fcol2:
        if st.button("❌ 取消", use_container_width=True, key="forge_cancel"):
            st.session_state.trpg_stage = "idle"
            st.rerun()


# -------------------- 角色卡编辑：card_edit 阶段 --------------------
if st.session_state.trpg_stage == "card_edit":
    st.subheader("✏️ 编辑角色卡")
    draft = st.session_state.trpg_card_draft
    if draft is None:
        st.session_state.trpg_stage = "idle"
        st.rerun()
    with st.container(border=True):
        c_name = st.text_input("角色名", value=draft.name, key="cedit_name")
        c_desc = st.text_area("角色描述（外貌/背景/设定）", value=draft.description, height=120, key="cedit_desc")
        c_personality = st.text_input("性格摘要", value=draft.personality, key="cedit_personality")
        c_first = st.text_area("开场白（{{char}}/{{user}} 宏可用）", value=draft.first_mes, height=80, key="cedit_first")
        c_example = st.text_area("示例对话（<START> 分隔）", value=draft.mes_example, height=120, key="cedit_example")
        c_sysprompt = st.text_area("角色级主提示词（留空用默认扮演指令）", value=draft.system_prompt, height=60, key="cedit_sys")
        c_phi = st.text_area("史后指令（压在历史后的最终指令）", value=draft.post_history_instructions, height=60, key="cedit_phi")
        c_depth = st.text_input("角色注（注入历史末尾前的提醒）", value=draft.depth_prompt, key="cedit_depth")
        c_talk = st.slider("发言积极性 talkativeness", 0.0, 1.0, float(draft.talkativeness), 0.1, key="cedit_talk")

        col1, col2 = st.columns(2)
        with col1:
            if st.button("💾 保存角色卡", type="primary", use_container_width=True):
                if not c_name.strip():
                    st.warning("角色名不能为空。")
                else:
                    CARD_STORE.save(CharacterCard(
                        name=c_name.strip(), description=c_desc, personality=c_personality,
                        first_mes=c_first, mes_example=c_example, system_prompt=c_sysprompt,
                        post_history_instructions=c_phi, depth_prompt=c_depth,
                        talkativeness=c_talk, tags=draft.tags,
                    ))
                    st.session_state.trpg_stage = "idle"
                    st.rerun()
        with col2:
            if st.button("❌ 取消", use_container_width=True, key="cedit_cancel"):
                st.session_state.trpg_stage = "idle"
                st.rerun()


# -------------------- wiki 检查：wiki_view 阶段 --------------------
if st.session_state.trpg_stage == "wiki_view":
    _wv_state = get_state()
    _wv_wiki = _wv_state.wiki if _wv_state else None
    st.subheader("🔍 世界wiki 检查")
    if _wv_wiki is None:
        st.info("本会话尚未创建世界wiki。")
        if st.button("❌ 返回冒险"):
            st.session_state.trpg_stage = "idle"
            st.rerun()
    else:
        st.caption(f"《{_wv_wiki.title}》 v{_wv_wiki.version} · {_wv_wiki.stats()['pages']}页 · 随回合自动演进")

        with st.expander("📑 目录"):
            st.markdown(_wv_wiki.index_markdown())

        wcol1, wcol2 = st.columns([1, 2])
        with wcol1:
            _wv_cat = st.selectbox("类别", options=WIKI_CATEGORIES, key="wiki_view_cat")
        with wcol2:
            _wv_pages = _wv_wiki.pages_by_category(_wv_cat)
            _wv_options = [p.title for p in _wv_pages]
            _wv_title = st.selectbox("页面", options=_wv_options, key="wiki_view_page") if _wv_options else None

        _wv_page = _wv_wiki.find_by_title(_wv_title) if _wv_title else None
        if _wv_page is None:
            st.info("该类别下暂无页面。")
        else:
            with st.container(border=True):
                st.markdown(f"#### [{_wv_page.category}] {_wv_page.title}")
                if _wv_page.infobox:
                    _box = "｜".join(
                        f"**{k}**：{', '.join(str(x) for x in v) if isinstance(v, list) else v}"
                        for k, v in _wv_page.infobox.items()
                    )
                    st.caption(_box)
                st.markdown(_wv_page.content or "（暂无内容）")
                if _wv_page.links:
                    st.caption(f"交叉链接：{'、'.join(_wv_page.links)}")

            with st.expander("✏️ 修订本页正文"):
                _wv_content = st.text_area(
                    "正文（Markdown）",
                    value=_wv_page.content,
                    height=240,
                    key=f"wiki_view_content_{_wv_page.normalized_id()}",
                )
                if st.button("💾 保存修订", type="primary", key="wiki_view_save"):
                    _wv_page.content = _wv_content
                    _wv_wiki.upsert_page(_wv_page)
                    _wv_wiki.log_entry(f"edit | TRPG 检查页人工修订「{_wv_page.title}」")
                    save_state()
                    st.success("已保存，后续回合将以此为准。")
                    st.rerun()

        if st.button("❌ 返回冒险", use_container_width=True):
            st.session_state.trpg_stage = "idle"
            st.rerun()


# -------------------- 主区：冒险进行 --------------------
_state = get_state()
if _state is None and st.session_state.trpg_stage == "idle":
    st.info("🎲 还没有进行中的冒险。点击侧边栏「➕ 新冒险」开团，或从会话列表加载。")

if _state is not None and st.session_state.trpg_stage == "idle":
    st.markdown(f"### 🎲 {_state.title}")
    if _state.scenario:
        st.caption(f"战役场景：{_state.scenario[:200]}")

    # 对话历史
    for msg in _state.messages:
        if msg.kind == "user":
            st.chat_message("user").write(msg.content)
        elif msg.kind == "dm":
            with st.chat_message("assistant", avatar="🎲"):
                st.caption("DM")
                st.markdown(msg.content)
        elif msg.kind == "character":
            with st.chat_message("assistant", avatar="🎭"):
                st.caption(msg.name)
                st.markdown(msg.content)
        else:
            st.caption(f"⚙️ {msg.content}")

    # 操作行
    ac1, ac2, ac3, ac4 = st.columns(4)
    with ac1:
        if st.button("🗣️ DM 继续", use_container_width=True, disabled=(client is None)):
            session = make_session(_state, client)
            try:
                with st.status("🎲 DM 主持中...", expanded=True) as status:
                    status.write("旁白与裁决...")
                    new_msgs = session.dm_continue()
                    status.update(label="回合完成", state="complete")
                save_state()
                st.rerun()
            except Exception as e:
                st.error(f"❌ DM 回合失败：{e}")
    with ac2:
        dice_notation = st.text_input("骰子", value="1d20", key="dice_notation", label_visibility="collapsed", placeholder="1d20+3")
        if st.button("🎲 掷骰", use_container_width=True):
            try:
                total, detail = roll(dice_notation)
                _state.messages.append(ChatMessage(
                    name="系统", kind="system", content=f"🎲 掷骰结果：{detail}"
                ))
                save_state()
                st.rerun()
            except ValueError as e:
                st.error(str(e))
    with ac3:
        if st.button("📖 记录到 wiki", use_container_width=True, disabled=(client is None or _state.wiki is None)):
            session = make_session(_state, client)
            try:
                with st.spinner("📖 正在把最近进展维护进 wiki..."):
                    changed, deleted = session.maintain_wiki()
                save_state()
                st.success(f"wiki 已更新 {changed} 页" + (f"，删除 {deleted} 页" if deleted else ""))
                st.rerun()
            except Exception as e:
                st.error(f"❌ wiki 维护失败：{e}")
    with ac4:
        if st.button("⏪ 重说上一条", use_container_width=True, disabled=(client is None or not _state.messages)):
            session = make_session(_state, client)
            try:
                with st.spinner("⏪ 重新生成..."):
                    session.regenerate_last()
                save_state()
                st.rerun()
            except Exception as e:
                st.error(f"❌ 重说失败：{e}")

    # 玩家输入
    user_text = st.chat_input(
        f"以「{_state.persona.name}」的身份行动或说话…" if _state.mode == "扮演" else "导演指令…"
    )
    if user_text and user_text.strip():
        if client is None:
            st.error("请先配置 API Key。")
        else:
            session = make_session(_state, client)
            try:
                with st.status("🎲 回合进行中...", expanded=True) as status:
                    status.write("🎲 DM 旁白与裁决...")
                    new_msgs = session.user_say(user_text.strip())
                    speakers = [m.name for m in new_msgs if m.kind == "character"]
                    if speakers:
                        status.write(f"🎭 角色发言：{'、'.join(speakers)}")
                    status.update(label="回合完成", state="complete")
                save_state()
                st.rerun()
            except Exception as e:
                st.error(f"❌ 回合失败：{e}")
