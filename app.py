"""写作助理 Agent —— 集成 .docx 编辑器、上下文记忆与文档中心交互的 Streamlit GUI。"""

import json
import os
import sys
import hashlib
from datetime import datetime
from pathlib import Path

import streamlit as st

# 将 src 加入 Python 路径，确保能导入 writing_assistant 包
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from writing_assistant import (
    Character,
    CoCreationSession,
    CollaborativeWritingPipeline,
    CollaborativeWritingResult,
    ContinuationAgent,
    DeepSeekClient,
    DistillationAgent,
    DocxIO,
    DocumentMemory,
    EditorCouncilAgent,
    ImagePromptAgent,
    LintIssue,
    PlotOutline,
    ReferenceAgent,
    ReferenceWork,
    SettingFeedbackAgent,
    SkillStore,
    UnderstandingAgent,
    WikiPage,
    WIKI_CATEGORIES,
    WorldRule,
    WorldSimulationAgent,
    WorldWiki,
    WorldWikiAgent,
    WorkStore,
    WritingOptimizer,
)
from ui.nasa_punk import (
    deck_header,
    inject_theme,
    module_label,
    pixel_clock,
    telemetry_strip,
)


# -------------------- 页面配置 --------------------
st.set_page_config(
    page_title="写作助理 · WRITING DECK",
    page_icon="✍️",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme()


# -------------------- 工具函数 --------------------
@st.cache_resource
def get_client(model_id: str, base_url: str, api_key: str, timeout=None):
    """缓存 LLM 客户端，避免重复创建；timeout 缺省时读取 LLM_TIMEOUT 环境变量。"""
    return DeepSeekClient(
        model_id=model_id,
        base_url=base_url,
        api_key=api_key,
        timeout=timeout,
    )


def get_pipeline() -> CollaborativeWritingPipeline:
    """按当前世界wiki构造协作流水线（统一入口，替代各处重复实例化）。"""
    return CollaborativeWritingPipeline(client, world_wiki=st.session_state.world_wiki)


def get_wiki_agent() -> WorldWikiAgent:
    """构造世界wiki维护 Agent（统一入口）。"""
    return WorldWikiAgent(client)


def sync_editor_widget() -> None:
    """请求下轮 rerun 同步编辑器内容。

    document_editor widget 一旦在本轮实例化，其 session key 即被 Streamlit 锁定，
    因此经 pending 机制在下轮脚本开头（widget 实例化之前）应用。
    """
    st.session_state["_pending_document_text"] = ensure_memory().document_text


def sync_setting_editor_widget() -> None:
    """请求下轮 rerun 同步设定编辑器内容（同 document_editor 的 pending 机制）。"""
    st.session_state["_pending_setting_text"] = ensure_memory().setting_text


def build_full_context(context: str, understanding: str) -> str:
    """拼接协作流水线上下文：已确认理解 + 原文。"""
    return (
        f"【已确认的文本理解】\n{understanding}\n\n【原文上下文】\n{context}"
        if understanding else context
    )


def render_violations(violations) -> None:
    """统一渲染符号校验违规列表。"""
    for v in violations:
        with st.expander(f"[{v.severity}] {v.type}"):
            st.markdown(f"**问题：** {v.description}")
            st.markdown(f"**建议：** {v.suggestion}")
            if v.related_entities:
                st.caption(f"相关实体：{', '.join(v.related_entities)}")


def perform_wiki_update() -> None:
    """主文本→wiki 增量更新（检测故事新增文本→LLM维护→记录主文本锚点）。"""
    wb = st.session_state.world_wiki
    memory = ensure_memory()
    new_text, mode = wb.extract_new_text(memory.document_text)
    if not new_text:
        st.info("主文本无新增内容，世界wiki 已是最新。")
        return
    note = "文档中部存在改动，以下新增文本取自末尾窗口" if mode == "modified" else ""
    mode_label = f"中部改动（末尾窗口 {len(new_text)} 字）" if mode == "modified" else f"新增 {len(new_text)} 字"
    try:
        with st.spinner(f"🔄 检测到{mode_label}，正在维护世界wiki..."):
            new_wb, changed, deleted = get_wiki_agent().update_from_text(wb, new_text, note=note)
        new_wb.mark_source(memory.document_text)
        st.session_state.world_wiki = new_wb
        memory.world_wiki = new_wb
        parts = []
        if changed:
            parts.append(f"更新 {len(changed)} 页：{'、'.join(changed[:5])}")
        if deleted:
            parts.append(f"删除 {len(deleted)} 页：{'、'.join(deleted[:5])}")
        record_action(
            action="世界wiki增量更新",
            input_summary=mode_label,
            output_summary="；".join(parts) if parts else "无页面变更",
        )
        if parts:
            st.success(f"✅ 世界wiki 已{'；'.join(parts)}")
        else:
            st.info("新增内容未引起页面变更，来源锚点已更新。")
    except Exception as e:
        st.error(f"❌ 世界wiki 更新失败：{e}")


def perform_setting_update() -> None:
    """设定文本→wiki 更新（canon 对齐，经天意干预管线；锚点在 intervene 内部记录）。"""
    wb = st.session_state.world_wiki
    memory = ensure_memory()
    if not wb.setting_changed(memory.setting_text):
        st.info("设定文本无变化，世界wiki 已是最新。")
        return
    try:
        with st.status("⚙️ 正在按设定文本维护世界wiki...", expanded=True) as status:
            new_wb, changed = get_wiki_agent().intervene(
                wb,
                memory.setting_text,
                progress=lambda t: status.write(t),
            )
            status.update(label=f"设定对齐完成：变更 {len(changed)} 页", state="complete")
        st.session_state.world_wiki = new_wb
        memory.world_wiki = new_wb
        record_action(
            action="世界wiki按设定更新",
            input_summary=f"设定文本 {len(memory.setting_text)} 字",
            output_summary=f"变更 {len(changed)} 页：{'、'.join(changed[:5])}" if changed else "无页面变更",
        )
        if changed:
            st.success(f"✅ 世界wiki 已按设定更新 {len(changed)} 页：{'、'.join(changed[:8])}")
        else:
            st.info("设定变化未引起页面变更，锚点已更新。")
    except Exception as e:
        st.error(f"❌ 按设定更新失败：{e}")


def load_example_document() -> str:
    """加载示例文档内容。"""
    example_path = Path("data/examples/sample_setting.txt")
    if example_path.exists():
        return example_path.read_text(encoding="utf-8")
    return ""


def ensure_memory() -> DocumentMemory:
    """确保 session_state 中存在 DocumentMemory。"""
    if "memory" not in st.session_state:
        st.session_state.memory = DocumentMemory()
    return st.session_state.memory


def update_document_text(new_text: str, filename: str = "") -> None:
    """更新文档文本并清空依赖状态。"""
    memory = ensure_memory()
    memory.update_document(new_text, filename=filename)
    # 同步更新文本编辑器的 keyed widget 值，避免 Streamlit 使用旧缓存
    st.session_state["document_editor"] = new_text
    st.session_state["selected_text_input"] = ""
    # 允许同名文件再次上传（清空/换文档后旧 flag 失效）
    st.session_state.last_uploaded_filename = ""
    # 文档变化时清空相关结果与状态
    reset_results()
    reset_understanding_state()
    reset_collab_state()
    reset_cocreation_state()


def record_action(action: str, input_summary: str, output_summary: str) -> None:
    """记录操作历史。"""
    memory = ensure_memory()
    memory.record(action, input_summary, output_summary)


def _result_defaults() -> dict:
    """各结果展示项的默认值。"""
    return {
        "feedback_result": "",
        "image_prompts": [],
        "optimization_result": None,
        "continuation_result": None,
        "collaborative_result": None,
        "collab_result_mode": "continue",
    }


def reset_results() -> None:
    """清空所有结果展示项。"""
    for key, value in _result_defaults().items():
        st.session_state[key] = value


def reset_understanding_state() -> None:
    """重置理解对齐状态机。"""
    st.session_state.understanding_stage = "idle"
    st.session_state.pending_action = ""
    st.session_state.understanding_text = ""
    st.session_state.understanding_corrected = ""
    st.session_state.understanding_doc_hash = ""


def reset_collab_state() -> None:
    """重置协作流水线多阶段状态。"""
    st.session_state.collab_stage = "idle"
    st.session_state.collab_mode = "continue"
    st.session_state.collab_context = ""
    st.session_state.collab_understanding = ""
    st.session_state.collab_research_brief = None
    st.session_state.collab_user_background = ""
    st.session_state.collab_plot_outline = None
    st.session_state.collab_user_plot_guidance = ""
    st.session_state.collab_draft = ""
    st.session_state.collab_draft_violations = []
    st.session_state.collab_redteam_report = None
    st.session_state.collab_revision_count = 0
    st.session_state.collab_simulation = None


def reset_cocreation_state() -> None:
    """重置共创续写会话状态。"""
    st.session_state.cocreation_stage = "idle"
    st.session_state.cocreation_session = None


def get_reference_context() -> str:
    """同人模式启用且有参考作品时，返回可注入各 Agent 的参考上下文文本。"""
    if st.session_state.get("doujin_enabled") and st.session_state.get("reference_work"):
        return ReferenceAgent.to_context(st.session_state.reference_work)
    return ""


# 风格 skill 持久化目录（绝对路径，避免工作目录影响）
STYLE_STORE = SkillStore(PROJECT_ROOT / "data" / "styles")

# 作品repo 持久化目录（多作品管理：文档/记忆/wiki/快照）
WORK_STORE = WorkStore(PROJECT_ROOT / "data" / "works")


def bootstrap_work() -> None:
    """启动自举：从作品repo 加载激活作品；无注册表则以当前会话创建默认作品（旧用户无感迁移）。"""
    if st.session_state.get("work_bootstrapped"):
        return
    st.session_state.work_bootstrapped = True
    active = WORK_STORE.active_id()
    if not active:
        memory = ensure_memory()
        title = memory.metadata.get("title") or "默认作品"
        work_id = WORK_STORE.create_work(title)
        if memory.document_text.strip() or memory.world_wiki is not None:
            WORK_STORE.save_work(work_id, memory)
        st.session_state.active_work_id = work_id
        return
    st.session_state.active_work_id = active
    _doc, mem = WORK_STORE.load_work(active)
    st.session_state.memory = mem
    st.session_state["document_editor"] = mem.document_text
    st.session_state["selected_text_input"] = mem.selected_text
    st.session_state["setting_editor"] = mem.setting_text


def switch_work(work_id: str) -> None:
    """切换作品：保存当前 → 加载目标 → 重置全部派生状态。"""
    prev_id = st.session_state.get("active_work_id", "")
    if prev_id and WORK_STORE.work_dir(prev_id).is_dir():
        WORK_STORE.save_work(prev_id, ensure_memory())
    _doc, mem = WORK_STORE.load_work(work_id)
    WORK_STORE.set_active(work_id)
    st.session_state.active_work_id = work_id
    st.session_state.memory = mem
    st.session_state["document_editor"] = mem.document_text
    st.session_state["selected_text_input"] = mem.selected_text
    st.session_state["setting_editor"] = mem.setting_text
    st.session_state.world_wiki = mem.world_wiki
    st.session_state.reference_work = mem.reference_work
    reset_results()
    reset_understanding_state()
    reset_collab_state()
    reset_cocreation_state()
    st.session_state.world_wiki_stage = "idle"
    st.session_state.world_wiki_chat_history = []
    st.session_state.wiki_lint_report = None
    st.session_state.wiki_fix_queue = []
    st.session_state.reference_draft = None
    st.session_state.council_report = None
    st.session_state.repo_last_saved_key = ""
    st.rerun()


def autosave_if_dirty() -> None:
    """自动保存钩子：文档/记忆/wiki 有变化时保存当前作品，并按节流规则快照。"""
    if not st.session_state.get("repo_autosave", True):
        return
    work_id = st.session_state.get("active_work_id", "")
    if not work_id:
        return
    memory = ensure_memory()
    wb_ver = st.session_state.world_wiki.version if st.session_state.get("world_wiki") else 0
    dirty_key = f"{memory.metadata.get('updated_at', '')}:{wb_ver}"
    if dirty_key == st.session_state.get("repo_last_saved_key", ""):
        return
    WORK_STORE.save_work(work_id, memory)
    st.session_state.repo_last_saved_key = dirty_key
    if WORK_STORE.should_snapshot(work_id, memory.document_text):
        WORK_STORE.snapshot(work_id, reason="auto")


def get_style_context() -> str:
    """二重身：激活某风格 skill 时，返回可注入各 Agent 的写作风格上下文。"""
    author = st.session_state.get("active_style_author", "")
    if author:
        skill = STYLE_STORE.load(author)
        if skill:
            return DistillationAgent.to_context(skill)
    return ""


def get_doc_hash(text: str) -> str:
    """计算文档文本哈希，用于判断理解是否可复用。"""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


@st.cache_data(show_spinner=False)
def _memory_json_cached(cache_key: str) -> str:
    """记忆导出 JSON（每次 rerun 不重复序列化，cache_key 变化才重建）。"""
    return json.dumps(ensure_memory().to_dict(), ensure_ascii=False, indent=2)


@st.cache_data(show_spinner=False)
def _docx_bytes_cached(cache_key: str) -> bytes:
    """文档 .docx 字节流缓存。"""
    return DocxIO.to_bytes(ensure_memory().document_text)


@st.cache_data(show_spinner=False)
def _wiki_markdown_cached(cache_key: str) -> str:
    """世界wiki Markdown 导出缓存。"""
    wb = st.session_state.get("world_wiki")
    return wb.to_markdown() if wb else ""


@st.cache_data(show_spinner=False)
def _council_json_cached(cache_key: str) -> str:
    """集群审议报告 JSON 缓存。"""
    report = st.session_state.get("council_report")
    return report.model_dump_json(indent=2) if report else ""


def _memory_cache_key() -> str:
    """记忆导出缓存键：文档哈希 + 历史长度 + wiki 版本。"""
    mem = ensure_memory()
    wb_ver = st.session_state.world_wiki.version if st.session_state.get("world_wiki") else 0
    return f"{get_doc_hash(mem.document_text)}:{len(mem.history)}:{wb_ver}"


def get_council_guidance() -> str:
    """若集群审议报告缓存与当前文档匹配，返回其中的改写指导，否则返回空串。"""
    report = st.session_state.get("council_report")
    if not report or not report.revision_guidance:
        return ""
    memory = ensure_memory()
    if st.session_state.get("council_doc_hash", "") != get_doc_hash(memory.document_text):
        return ""
    return report.revision_guidance


def get_simulation_context() -> str:
    """世界推演：若有缓存的推演轨迹，返回可注入 PlotAgent 的轨迹文本。"""
    result = st.session_state.get("collab_simulation")
    if result and result.beats:
        return result.to_context()
    return ""


def get_understanding_source(action: str) -> str:
    """理解对齐的文本来源（主文本/设定文本严格分流）。

    设定评价 → 设定文本；其余功能（续写/优化/协作/生图/集群审议）→ 主文本。
    """
    memory = ensure_memory()
    if action == "设定评价":
        return memory.setting_text
    return memory.document_text


def start_understanding(action: str) -> None:
    """启动理解对齐流程。"""
    # 按功能分流取文本（设定类读设定文本，创作类读主文本）
    text = get_understanding_source(action)
    doc_hash = get_doc_hash(text)
    # 若文档未变化且已有理解，直接复用
    if (
        st.session_state.understanding_doc_hash == doc_hash
        and st.session_state.understanding_text
    ):
        st.session_state.understanding_corrected = st.session_state.understanding_text
    else:
        with st.spinner("🔍 正在理解文本..."):
            agent = UnderstandingAgent(client)
            result = agent.run(text)
            st.session_state.understanding_text = result
            st.session_state.understanding_corrected = result
            st.session_state.understanding_doc_hash = doc_hash
    st.session_state.understanding_stage = "reviewing"
    st.session_state.pending_action = action
    st.rerun()


# -------------------- 侧边栏：全局配置与文档操作 --------------------
module_label(st.sidebar, "SYS // 全局配置")

model_id = st.sidebar.selectbox(
    "选择模型",
    options=["deepseek-v4-flash", "deepseek-v4-pro"],
    index=0,
)

temperature = st.sidebar.slider(
    "Temperature（创意度）",
    min_value=0.0,
    max_value=1.5,
    value=0.7,
    step=0.1,
    help="当前主要影响续写与优化，评价与生图使用固定温度。",
)

base_url = st.sidebar.text_input(
    "API Base URL",
    value=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
)

api_key = st.sidebar.text_input(
    "API Key",
    value=os.getenv("LLM_API_KEY", ""),
    type="password",
    help="优先从 .env 读取；此处输入会覆盖环境变量。",
)

# 保存 API 配置到 .env（下次启动免输入；.env 已在 .gitignore 中，不会入库）
if api_key and api_key.startswith("sk-"):
    if st.sidebar.button(
        "💾 保存 API 配置到 .env",
        use_container_width=True,
        help="将当前模型/Base URL/API Key 写入项目根目录 .env 文件，下次启动自动生效。",
    ):
        try:
            from dotenv import set_key

            env_path = PROJECT_ROOT / ".env"
            if not env_path.exists():
                env_path.write_text(
                    "# DeepSeek API 配置\nLLM_MODEL_ID=\nLLM_BASE_URL=\nLLM_API_KEY=\nLLM_TIMEOUT=60\n",
                    encoding="utf-8",
                )
            set_key(str(env_path), "LLM_API_KEY", api_key, quote_mode="never")
            set_key(str(env_path), "LLM_BASE_URL", base_url, quote_mode="never")
            set_key(str(env_path), "LLM_MODEL_ID", model_id, quote_mode="never")
            st.sidebar.success("✅ 已保存到 .env，下次启动自动生效")
        except Exception as e:
            st.sidebar.error(f"❌ 保存失败：{e}")

# 初始化客户端
client = None
if api_key and api_key.startswith("sk-"):
    try:
        client = get_client(model_id=model_id, base_url=base_url, api_key=api_key)
        st.sidebar.success("✅ LLM 客户端已就绪")
    except Exception as e:
        st.sidebar.error(f"❌ 客户端初始化失败：{e}")
else:
    st.sidebar.warning("⚠️ 请输入有效的 API Key")

st.sidebar.markdown("---")
module_label(st.sidebar, "DOC // 文档操作")

# 上传 .docx（使用 flag 避免同一文件被重复处理）
if "last_uploaded_filename" not in st.session_state:
    st.session_state.last_uploaded_filename = ""

uploaded_file = st.sidebar.file_uploader("上传 .docx 文档", type=["docx"])
if uploaded_file is not None and uploaded_file.name != st.session_state.last_uploaded_filename:
    try:
        text = DocxIO.read_docx(uploaded_file.getvalue())
        update_document_text(text, filename=uploaded_file.name)
        st.session_state.last_uploaded_filename = uploaded_file.name
        st.sidebar.success(f"✅ 已加载：{uploaded_file.name}")
    except Exception as e:
        st.sidebar.error(f"❌ 读取失败：{e}")

# 加载示例
if st.sidebar.button("📄 加载示例文档", use_container_width=True):
    update_document_text(load_example_document(), filename="sample_setting.txt")

# 清空文档
if st.sidebar.button("🗑️ 清空文档", use_container_width=True):
    update_document_text("")

# -------------------- 侧边栏：作品库 --------------------
bootstrap_work()
st.sidebar.markdown("---")
module_label(st.sidebar, "REPO // 作品库")

_works = WORK_STORE.list_works()
_work_titles = {w["id"]: w["title"] for w in _works}
_work_ids = [w["id"] for w in _works]
_active = st.session_state.get("active_work_id", "")
_cur_idx = _work_ids.index(_active) if _active in _work_ids else 0

_sel_work = st.sidebar.selectbox(
    "当前作品",
    options=_work_ids,
    index=_cur_idx,
    format_func=lambda i: _work_titles.get(i, i),
    key="repo_work_select",
)
if _sel_work and _sel_work != _active:
    if st.sidebar.button("🔀 切换到该作品", use_container_width=True):
        switch_work(_sel_work)

with st.sidebar.expander("➕ 新建 / 管理"):
    _new_title = st.text_input("作品标题", key="repo_new_title", placeholder="如：雾都残响")
    if st.button("➕ 新建并切换", use_container_width=True) and _new_title.strip():
        switch_work(WORK_STORE.create_work(_new_title.strip()))
    if _active:
        if st.button("✏️ 重命名当前作品", use_container_width=True) and _new_title.strip():
            WORK_STORE.rename_work(_active, _new_title.strip())
            st.rerun()
        _confirm_del = st.checkbox("确认删除（不可恢复）", key="repo_del_confirm")
        if st.button("🗑️ 删除当前作品", use_container_width=True, disabled=not _confirm_del):
            WORK_STORE.delete_work(_active)
            _remaining = WORK_STORE.list_works()
            _target = _remaining[0]["id"] if _remaining else WORK_STORE.create_work("默认作品")
            switch_work(_target)

with st.sidebar.expander("📸 版本快照"):
    st.caption("自动快照只保留最新一份；手动快照不限量，可随意删除。")
    if st.button("📸 立即快照", use_container_width=True, disabled=not _active):
        _snap_name = WORK_STORE.snapshot(_active, reason="manual")
        record_action(action="手动快照", input_summary=_snap_name, output_summary="")
        st.success(f"已快照：{_snap_name}")
    for _sname in WORK_STORE.list_snapshots(_active)[:8]:
        _sc1, _sc2, _sc3 = st.sidebar.columns([3, 1, 1])
        _sc1.caption(_sname[:24])
        if _sc2.button("恢复", key=f"repo_restore_{_sname}"):
            _snap_text = WORK_STORE.restore_snapshot(_active, _sname)
            if _snap_text is not None:
                update_document_text(_snap_text)
                record_action(action="恢复快照", input_summary=_sname, output_summary=f"{len(_snap_text)}字")
                st.rerun()
        if _sc3.button("删除", key=f"repo_snap_del_{_sname}"):
            WORK_STORE.delete_snapshot(_active, _sname)
            st.rerun()

# freshness 联动：wiki 落后主文本/设定文本时分别提示一键更新
_wb_fresh = st.session_state.get("world_wiki")
btn_repo_update = False
btn_repo_update_setting = False
_mem_repo = ensure_memory()
if _wb_fresh is not None:
    if _mem_repo.document_text.strip():
        _lag_text, _lag_mode = _wb_fresh.extract_new_text(_mem_repo.document_text)
        if _lag_text:
            st.sidebar.caption(f"⚠️ wiki 落后主文本 {len(_lag_text)} 字")
            btn_repo_update = st.sidebar.button("📖 按主文本更新", use_container_width=True, disabled=(client is None), key="btn_repo_update")
    if _wb_fresh.setting_changed(_mem_repo.setting_text):
        st.sidebar.caption("⚠️ wiki 与设定文本不一致")
        btn_repo_update_setting = st.sidebar.button("⚙️ 按设定文本更新", use_container_width=True, disabled=(client is None), key="btn_repo_update_setting")

st.session_state.repo_autosave = st.sidebar.checkbox(
    "自动保存",
    value=st.session_state.get("repo_autosave", True),
    help="文档/记忆/wiki 有变化时自动写入作品库，并按节流规则自动快照（>500字或>30分钟）。",
)

st.sidebar.markdown("---")
module_label(st.sidebar, "MEM // 上下文记忆")

# 保存记忆
memory_json = _memory_json_cached(_memory_cache_key())
st.sidebar.download_button(
    "💾 保存记忆",
    data=memory_json,
    file_name=f"memory_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
    mime="application/json",
    use_container_width=True,
)

# 加载记忆（使用 flag 避免同一文件被重复处理）
if "last_uploaded_memory" not in st.session_state:
    st.session_state.last_uploaded_memory = ""

uploaded_memory = st.sidebar.file_uploader("加载记忆 JSON", type=["json"])
if uploaded_memory is not None and uploaded_memory.name != st.session_state.last_uploaded_memory:
    try:
        data = json.loads(uploaded_memory.read().decode("utf-8"))
        st.session_state.memory = DocumentMemory.from_dict(data)
        st.session_state.last_uploaded_memory = uploaded_memory.name
        # 同步编辑器与选中段落的 widget 值
        st.session_state["document_editor"] = st.session_state.memory.document_text
        st.session_state["selected_text_input"] = st.session_state.memory.selected_text
        st.session_state["setting_editor"] = st.session_state.memory.setting_text
        # 同步世界wiki与参考作品到会话状态（否则 Agent 仍使用旧值）
        st.session_state.world_wiki = st.session_state.memory.world_wiki
        st.session_state.reference_work = st.session_state.memory.reference_work
        st.sidebar.success("✅ 记忆已恢复")
    except Exception as e:
        st.sidebar.error(f"❌ 记忆加载失败：{e}")

if st.sidebar.button("🧹 清空记忆", use_container_width=True):
    st.session_state.memory = DocumentMemory()
    reset_results()
    reset_understanding_state()
    reset_collab_state()
    reset_cocreation_state()
    # 清空世界wiki状态
    st.session_state.world_wiki = None
    st.session_state.world_wiki_stage = "idle"
    st.session_state.world_wiki_chat_history = []
    st.session_state.wiki_lint_report = None
    st.session_state.wiki_fix_queue = []
    # 清空同人模式参考作品状态
    st.session_state.reference_work = None
    st.session_state.reference_stage = "idle"
    # 清空二重身激活风格
    st.session_state.active_style_author = ""
    st.session_state.style_stage = "idle"
    st.session_state.repo_last_saved_key = ""
    st.rerun()

st.sidebar.markdown("---")
module_label(st.sidebar, "SEL // 选中段落")
st.sidebar.caption("在文档中选中要处理的文段，复制到下方：")

memory = ensure_memory()
# 不传 value：初值由 session state 初始化提供，避免与 keyed widget 冲突告警
if "selected_text_input" not in st.session_state:
    st.session_state["selected_text_input"] = memory.selected_text
selected_text = st.sidebar.text_area(
    "选中段落",
    height=150,
    key="selected_text_input",
)
memory.update_selected(selected_text)

# -------------------- 世界wiki状态初始化（须在使用前） --------------------
if "world_wiki_stage" not in st.session_state:
    st.session_state.world_wiki_stage = "idle"  # idle | generating | editing | chatting | linting | intervening
if "world_wiki_chat_history" not in st.session_state:
    st.session_state.world_wiki_chat_history = []
if "world_wiki" not in st.session_state:
    st.session_state.world_wiki = memory.world_wiki
if "wiki_lint_report" not in st.session_state:
    st.session_state.wiki_lint_report = None
if "wiki_lint_version" not in st.session_state:
    st.session_state.wiki_lint_version = (-1, "")
if "wiki_lint_deep" not in st.session_state:
    st.session_state.wiki_lint_deep = False
if "wiki_fix_queue" not in st.session_state:
    st.session_state.wiki_fix_queue = []

# -------------------- 侧边栏：世界wiki --------------------
st.sidebar.markdown("---")
module_label(st.sidebar, "LIB // 世界wiki")
wb = st.session_state.world_wiki
if wb:
    stats = wb.stats()
    st.sidebar.caption(f"v{stats['version']} | {stats['pages']}页 | {stats['characters']}角色 | {stats['rules']}规则")
else:
    st.sidebar.caption("尚未创建世界wiki")

col_wb1, col_wb2 = st.sidebar.columns(2)
with col_wb1:
    btn_wb_generate = st.sidebar.button("🤖 自动总结", use_container_width=True, disabled=(client is None))
with col_wb2:
    btn_wb_edit = st.sidebar.button("✏️ 浏览编辑", use_container_width=True, disabled=(wb is None))

col_wb3, col_wb4 = st.sidebar.columns(2)
with col_wb3:
    btn_wb_chat = st.sidebar.button("💬 对话维护", use_container_width=True, disabled=(client is None))
with col_wb4:
    btn_wb_lint = st.sidebar.button("🩺 体检", use_container_width=True, disabled=(client is None or wb is None))

col_wb5, col_wb6 = st.sidebar.columns(2)
with col_wb5:
    btn_wb_clear = st.sidebar.button("🗑️ 清空", use_container_width=True, disabled=(wb is None))
with col_wb6:
    btn_wb_update = st.sidebar.button(
        "📖 按主文本更新",
        use_container_width=True,
        disabled=(client is None or wb is None),
        help="检测主文本自上次更新以来的新增故事内容，增量维护世界wiki（故事进展通道）。",
    )

btn_wb_update_setting = st.sidebar.button(
    "⚙️ 按设定文本更新",
    use_container_width=True,
    disabled=(client is None or wb is None),
    help="以「02 设定甲板」的设定文本为准对齐世界wiki（canon 语义：冲突以设定为准，经天意干预管线）。",
)

btn_wb_intervene = st.sidebar.button(
    "⚡ 天意干预",
    use_container_width=True,
    disabled=(client is None),
    help="粘贴或上传系统性长篇设定文件，作为不可违背的「天意」注入世界wiki："
         "冲突卡片以设定文件为准改写，未涉及的卡片原样保留。",
)

if wb:
    st.sidebar.download_button(
        "📋 导出 Markdown",
        data=_wiki_markdown_cached(f"{wb.version}:{len(wb.pages)}"),
        file_name="world_wiki.md",
        mime="text/markdown",
    )

# -------------------- 侧边栏：同人模式 --------------------
st.sidebar.markdown("---")
module_label(st.sidebar, "REF // 同人模式")
doujin_enabled = st.sidebar.checkbox(
    "启用同人模式",
    value=st.session_state.get("doujin_enabled", False),
    help="启用后，所有创作功能会注入参考作品（原著）设定作为上下文。",
)
st.session_state.doujin_enabled = doujin_enabled

if "reference_work" not in st.session_state:
    st.session_state.reference_work = memory.reference_work
if "reference_stage" not in st.session_state:
    st.session_state.reference_stage = "idle"  # idle | retrieving | editing | extracting
if "reference_draft" not in st.session_state:
    st.session_state.reference_draft = None

if doujin_enabled:
    ref = st.session_state.reference_work
    if ref and ref.title:
        st.sidebar.caption(
            f"📖 {ref.title} | {len(ref.characters)}人物 | {len(ref.world_rules)}规则"
        )
    else:
        st.sidebar.caption("尚未设定参考作品")

    col_r1, col_r2 = st.sidebar.columns(2)
    with col_r1:
        btn_ref_retrieve = st.sidebar.button("🔍 智能检索", use_container_width=True, disabled=(client is None), key="btn_ref_retrieve")
    with col_r2:
        btn_ref_edit = st.sidebar.button("📝 手动编辑", use_container_width=True, key="btn_ref_edit")
    col_r3, col_r4 = st.sidebar.columns(2)
    with col_r3:
        btn_ref_extract = st.sidebar.button("📎 从文本提炼", use_container_width=True, disabled=(client is None), key="btn_ref_extract")
    with col_r4:
        btn_ref_clear = st.sidebar.button("🗑️ 清空", use_container_width=True, disabled=(ref is None), key="btn_ref_clear")
else:
    btn_ref_retrieve = btn_ref_edit = btn_ref_extract = btn_ref_clear = False

# -------------------- 侧边栏：二重身 --------------------
st.sidebar.markdown("---")
module_label(st.sidebar, "DOP // 二重身")
if "active_style_author" not in st.session_state:
    st.session_state.active_style_author = ""
if "style_stage" not in st.session_state:
    st.session_state.style_stage = "idle"

_style_authors = STYLE_STORE.list_authors()
_active_author = st.session_state.active_style_author
if _active_author and _active_author not in _style_authors:
    st.session_state.active_style_author = ""
    _active_author = ""

_style_options = ["（无）"] + _style_authors
_style_index = (_style_authors.index(_active_author) + 1) if _active_author else 0

selected_style = st.sidebar.selectbox(
    "激活风格",
    options=_style_options,
    index=_style_index,
    help="选中一个已蒸馏的写作风格 skill，注入所有创作功能。",
)
st.session_state.active_style_author = "" if selected_style == "（无）" else selected_style

col_s1, col_s2, col_s3 = st.sidebar.columns(3)
with col_s1:
    btn_style_distill = st.sidebar.button("🥃 蒸馏", use_container_width=True, disabled=(client is None), key="btn_style_distill")
with col_s2:
    btn_style_view = st.sidebar.button("📋 查看", use_container_width=True, disabled=(not st.session_state.active_style_author), key="btn_style_view")
with col_s3:
    btn_style_delete = st.sidebar.button("🗑️ 删除", use_container_width=True, disabled=(not st.session_state.active_style_author), key="btn_style_delete")

st.sidebar.markdown("---")
module_label(st.sidebar, "SIM // 世界推演")
sim_enabled = st.sidebar.checkbox(
    "启用世界推演",
    value=st.session_state.get("sim_enabled", False),
    help="以世界wiki规则为公理、当前世界状态为初始条件，束搜索推演场景节拍轨迹，"
         "注入 PlotAgent 作为情节骨架参考（每次协作约 +9 次 LLM 调用）。",
)
st.session_state.sim_enabled = sim_enabled
if sim_enabled:
    with st.sidebar.expander("推演参数"):
        st.slider("推演深度（拍数）", 1, 5, 3, key="sim_depth")
        st.slider("分支候选数", 2, 4, 3, key="sim_branching")
        st.slider("束宽（保留世界线）", 1, 3, 2, key="sim_beam")

st.sidebar.markdown("---")
module_label(st.sidebar, "OPS // 操作")

# 图片类型与目标模型放在侧边栏，与生图按钮一起
image_type = st.sidebar.selectbox(
    "图片类型",
    options=["概念图", "角色", "场景", "氛围板"],
    index=2,
)
target_model = st.sidebar.selectbox(
    "目标模型",
    options=["midjourney", "gpt-image"],
    index=0,
)
prompt_count = st.sidebar.slider(
    "生成数量",
    min_value=1,
    max_value=5,
    value=3,
)

btn_evaluate = st.sidebar.button(
    "📝 设定评价",
    use_container_width=True,
    disabled=(client is None),
)
btn_council = st.sidebar.button(
    "🗳️ 集群审议",
    use_container_width=True,
    disabled=(client is None),
    help="多位编辑 Agent 从不同角度并行审阅，主编聚合输出综合评价报告（缓存后可用作改写指导）",
)
btn_image = st.sidebar.button(
    "🎨 生成图片提示词",
    use_container_width=True,
    disabled=(client is None),
)
btn_optimize = st.sidebar.button(
    "✨ 优化写作",
    use_container_width=True,
    disabled=(client is None),
)
btn_continue = st.sidebar.button(
    "📖 续写",
    use_container_width=True,
    disabled=(client is None),
)
btn_collab_continue = st.sidebar.button(
    "🤝 三智能体协作续写",
    use_container_width=True,
    disabled=(client is None),
    help="ResearchAgent 调研 → PlotAgent 编排 → LanguageAgent 润色",
)
btn_collab_rewrite = st.sidebar.button(
    "🤝 三智能体协作改写",
    use_container_width=True,
    disabled=(client is None),
    help="对选中段落进行调研、编排、润色三段式协作改写",
)
btn_cocreation = st.sidebar.button(
    "🌀 共创续写",
    use_container_width=True,
    disabled=(client is None),
    help="进入对话式共创页面：逐轮输入走向提示词，三智能体协作成文，可编辑后继续",
)

st.sidebar.markdown("---")
st.sidebar.info(
    "本工具基于 DeepSeek API，支持 .docx 文档编辑、上下文记忆、"
    "设定评价、文生图提示词、段落优化、自动续写与三智能体协作写作。"
)


# -------------------- Session State 初始化 --------------------
memory = ensure_memory()
if "work_bootstrapped" not in st.session_state:
    st.session_state.work_bootstrapped = False
if "active_work_id" not in st.session_state:
    st.session_state.active_work_id = ""
if "repo_autosave" not in st.session_state:
    st.session_state.repo_autosave = True
if "repo_last_saved_key" not in st.session_state:
    st.session_state.repo_last_saved_key = ""
for key, value in _result_defaults().items():
    if key not in st.session_state:
        st.session_state[key] = value
if "council_report" not in st.session_state:
    st.session_state.council_report = None
if "council_doc_hash" not in st.session_state:
    st.session_state.council_doc_hash = ""

# 理解对齐状态机
if "understanding_stage" not in st.session_state:
    st.session_state.understanding_stage = "idle"
if "pending_action" not in st.session_state:
    st.session_state.pending_action = ""
if "understanding_text" not in st.session_state:
    st.session_state.understanding_text = ""
if "understanding_corrected" not in st.session_state:
    st.session_state.understanding_corrected = ""
if "understanding_doc_hash" not in st.session_state:
    st.session_state.understanding_doc_hash = ""

# 协作流水线多阶段状态
if "collab_stage" not in st.session_state:
    st.session_state.collab_stage = "idle"  # idle | research_review | plot_review | final_review
if "collab_mode" not in st.session_state:
    st.session_state.collab_mode = "continue"  # continue（协作续写）| rewrite（协作改写）
if "collab_context" not in st.session_state:
    st.session_state.collab_context = ""
if "collab_understanding" not in st.session_state:
    st.session_state.collab_understanding = ""
if "collab_research_brief" not in st.session_state:
    st.session_state.collab_research_brief = None
if "collab_user_background" not in st.session_state:
    st.session_state.collab_user_background = ""
if "collab_plot_outline" not in st.session_state:
    st.session_state.collab_plot_outline = None
if "collab_user_plot_guidance" not in st.session_state:
    st.session_state.collab_user_plot_guidance = ""
# 成文审阅（final_review）阶段状态
if "collab_draft" not in st.session_state:
    st.session_state.collab_draft = ""
if "collab_draft_violations" not in st.session_state:
    st.session_state.collab_draft_violations = []
if "collab_redteam_report" not in st.session_state:
    st.session_state.collab_redteam_report = None
if "collab_revision_count" not in st.session_state:
    st.session_state.collab_revision_count = 0

# 共创续写会话状态
if "cocreation_stage" not in st.session_state:
    st.session_state.cocreation_stage = "idle"  # idle | active
if "cocreation_session" not in st.session_state:
    st.session_state.cocreation_session = None
# 世界推演轨迹缓存
if "collab_simulation" not in st.session_state:
    st.session_state.collab_simulation = None

# 初始化 widget keyed 值，确保上传/记忆恢复后编辑器能正确显示
if "document_editor" not in st.session_state:
    st.session_state["document_editor"] = memory.document_text
if "selected_text_input" not in st.session_state:
    st.session_state["selected_text_input"] = memory.selected_text

# 应用上一轮登记的编辑器内容同步（须在 document_editor widget 实例化之前）
if "_pending_document_text" in st.session_state:
    st.session_state["document_editor"] = st.session_state.pop("_pending_document_text")
if "_pending_setting_text" in st.session_state:
    st.session_state["setting_editor"] = st.session_state.pop("_pending_setting_text")

# 世界wiki状态已在侧边栏前初始化


# -------------------- 主区域：任务头部 --------------------
st.markdown(
    "<div class='np-masthead'>"
    "<div class='np-mast-title'>✍ 写作助理"
    "<span class='np-mast-tag'>WRITING DECK</span></div>"
    "<div class='np-mast-sub'>Mission Console // DeepSeek 文档中心写作辅助</div>"
    "</div>",
    unsafe_allow_html=True,
)

# 遥测条：系统与上下文状态一览
_tel_wb = st.session_state.world_wiki
_tel_ref = st.session_state.reference_work
_tel_style = st.session_state.active_style_author
telemetry_strip(st, [
    ("模型 MODEL", model_id, "ok" if client else "warn"),
    ("LLM 链路 LINK", "ONLINE" if client else "OFFLINE", "ok" if client else "off"),
    ("世界wiki WIKI", f"v{_tel_wb.version} · {_tel_wb.stats()['pages']}P" if _tel_wb else "STANDBY", "ok" if _tel_wb else "off"),
    ("同人参考 REF", _tel_ref.title[:12] if (_tel_ref and _tel_ref.title) else "OFFLINE", "ok" if (_tel_ref and _tel_ref.title) else "off"),
    ("风格 STYLE", (_tel_style or "OFF")[:12], "ok" if _tel_style else "off"),
])

# -------------------- 01 // 文档甲板 --------------------
deck_header(st, "01", "文档甲板", "DOCUMENT DECK")
st.markdown(
    f"<div class='np-doc-title'>{memory.metadata.get('title', '未命名文档')}</div>",
    unsafe_allow_html=True,
)
cols = st.columns(4)
cols[0].metric("字数", memory.word_count())
cols[1].metric("段落数", memory.paragraph_count())
cols[2].metric("文件名", memory.metadata.get("filename", "—") or "—")
pixel_clock(cols[3], "最后更新 LAST SYNC", memory.metadata.get("updated_at", "—")[:16])

# 文档编辑区（不传 value：初值由 session state 初始化提供，避免与 keyed widget 冲突告警）
doc_text = st.text_area(
    "文档内容",
    height=500,
    placeholder="在此编辑文档，或从侧边栏上传 .docx...",
    key="document_editor",
)
# 同步文档内容
if doc_text != memory.document_text:
    memory.update_document(doc_text, filename=memory.metadata.get("filename", ""))

# 保存 .docx
st.download_button(
    label="💾 下载为 .docx",
    data=_docx_bytes_cached(get_doc_hash(memory.document_text)),
    file_name=f"{memory.metadata.get('title', 'document')}.docx",
    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
)


# -------------------- 02 // 设定甲板 --------------------
deck_header(st, "02", "设定甲板", "SETTING DECK")
st.caption(
    "设定文本与主文本严格分流：wiki 自动总结、设定评价、天意干预（设定直出）只读此处；"
    "续写/优化/协作等创作功能只读主文本。"
)
if "setting_editor" not in st.session_state:
    st.session_state["setting_editor"] = memory.setting_text
setting_text_value = st.text_area(
    "设定文本",
    height=260,
    placeholder="在此维护世界观设定集（角色、规则、科技、组织……），作为 wiki 与设定类功能的唯一设定来源。",
    key="setting_editor",
)
if setting_text_value != memory.setting_text:
    memory.update_setting_text(setting_text_value)
_cols = st.columns([1, 3])
with _cols[0]:
    if st.button("📤 选中段落追加到设定", use_container_width=True, disabled=(not memory.selected_text.strip()),
                 help="把侧边栏「选中段落」的内容追加到设定文本末尾（便于把主文本中的设定迁移过来）"):
        memory.update_setting_text(
            (memory.setting_text.rstrip() + "\n\n" + memory.selected_text.strip()).strip()
        )
        sync_setting_editor_widget()
        st.rerun()
with _cols[1]:
    st.caption(f"设定字数：{sum(1 for ch in memory.setting_text if not ch.isspace())}")


# -------------------- 处理操作：启动理解对齐 --------------------
if btn_evaluate:
    if not memory.setting_text.strip():
        st.warning("设定文本为空，请先到「02 设定甲板」填写设定（主文本与设定文本严格分流）。")
    else:
        start_understanding("设定评价")

if btn_council:
    if not memory.document_text.strip():
        st.warning("文档为空，请先输入或上传内容。")
    elif (
        st.session_state.council_report
        and st.session_state.council_doc_hash == get_doc_hash(memory.document_text)
    ):
        st.info("已缓存的集群审议报告与当前文档匹配，无需重复审议；如需重新审议，请在报告下方点击「重新审议」。")
    else:
        start_understanding("集群审议")

if btn_image:
    if not memory.selected_text.strip():
        st.warning("请先将要生成图片的文段复制到侧边栏「选中段落」中。")
    else:
        start_understanding("生图")

if btn_optimize:
    if not memory.selected_text.strip():
        st.warning("请先将要优化的文段复制到侧边栏「选中段落」中。")
    else:
        start_understanding("优化写作")

if btn_continue:
    if not memory.document_text.strip():
        st.warning("文档为空，无法续写。")
    else:
        start_understanding("续写")

if btn_collab_continue:
    if not memory.document_text.strip():
        st.warning("文档为空，无法协作续写。")
    else:
        start_understanding("协作续写")

if btn_collab_rewrite:
    if not memory.selected_text.strip():
        st.warning("请先将要改写的文段复制到侧边栏「选中段落」中。")
    else:
        start_understanding("协作改写")

if btn_cocreation:
    if not memory.document_text.strip():
        st.warning("文档为空，无法共创续写。")
    else:
        # 进入共创对话页面：清场其他阶段状态，开启新会话
        reset_understanding_state()
        reset_collab_state()
        st.session_state.cocreation_session = CoCreationSession(base_context=memory.document_text)
        st.session_state.cocreation_stage = "active"
        st.rerun()

# -------------------- 处理世界wiki操作 --------------------
if btn_wb_generate:
    if not memory.setting_text.strip():
        st.warning("设定文本为空，请先到「02 设定甲板」填写设定（wiki 摄入只读设定文本）。")
    else:
        st.session_state.world_wiki_stage = "generating"
        st.rerun()

if btn_wb_edit:
    if st.session_state.world_wiki is None:
        st.warning("请先生成世界wiki。")
    else:
        st.session_state.world_wiki_stage = "editing"
        st.rerun()

if btn_wb_chat:
    st.session_state.world_wiki_stage = "chatting"
    st.rerun()

if btn_wb_lint:
    st.session_state.world_wiki_stage = "linting"
    st.rerun()

if btn_wb_intervene:
    st.session_state.world_wiki_stage = "intervening"
    st.rerun()

if btn_wb_update or btn_repo_update:
    if not memory.document_text.strip():
        st.warning("主文本为空，无法更新。")
    else:
        perform_wiki_update()

if btn_wb_update_setting or btn_repo_update_setting:
    if not memory.setting_text.strip():
        st.warning("设定文本为空，请先到「02 设定甲板」填写设定。")
    elif st.session_state.world_wiki is None:
        st.warning("尚无世界wiki，请先「自动总结」或「天意干预」创建。")
    else:
        perform_setting_update()

if btn_wb_clear:
    st.session_state.world_wiki = None
    memory.world_wiki = None
    st.session_state.world_wiki_chat_history = []
    st.session_state.wiki_lint_report = None
    st.session_state.wiki_fix_queue = []
    st.rerun()


# -------------------- 处理同人模式操作 --------------------
if btn_ref_retrieve:
    st.session_state.reference_stage = "retrieving"
    st.rerun()

if btn_ref_edit:
    st.session_state.reference_draft = None
    st.session_state.reference_stage = "editing"
    st.rerun()

if btn_ref_extract:
    st.session_state.reference_stage = "extracting"
    st.rerun()

if btn_ref_clear:
    st.session_state.reference_work = None
    memory.reference_work = None
    st.session_state.reference_stage = "idle"
    st.rerun()


# -------------------- 处理二重身操作 --------------------
if btn_style_distill:
    st.session_state.style_stage = "distilling"
    st.rerun()

if btn_style_view:
    st.session_state.style_stage = "viewing"
    st.rerun()

if btn_style_delete:
    if st.session_state.active_style_author:
        STYLE_STORE.delete(st.session_state.active_style_author)
        st.session_state.active_style_author = ""
    st.session_state.style_stage = "idle"
    st.rerun()


# -------------------- 理解对齐：审阅阶段 --------------------
if st.session_state.understanding_stage == "reviewing":
    st.markdown("---")
    st.subheader(f"🔍 理解对齐 — 待执行：{st.session_state.pending_action}")

    with st.container(border=True):
        st.markdown("##### 📖 模型对文本的理解")
        st.markdown(st.session_state.understanding_text)

        st.markdown("##### ✏️ 你的勘误与纠偏")
        st.caption("请在下方修改模型的理解，修正后将作为上下文传入后续功能。若理解无误，直接点击「确认并执行」。")
        corrected = st.text_area(
            "纠偏后的理解",
            value=st.session_state.understanding_corrected,
            height=300,
            key="understanding_edit_area",
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("✅ 确认并执行", type="primary", use_container_width=True):
                st.session_state.understanding_corrected = corrected
                st.session_state.understanding_stage = "executing"
                st.rerun()
        with col2:
            if st.button("🔄 重新生成理解", use_container_width=True):
                st.session_state.understanding_text = ""
                st.session_state.understanding_corrected = ""
                st.session_state.understanding_doc_hash = ""
                start_understanding(st.session_state.pending_action)
        with col3:
            if st.button("❌ 取消", use_container_width=True):
                st.session_state.understanding_stage = "idle"
                st.session_state.pending_action = ""
                st.rerun()


# -------------------- 理解对齐：执行阶段 --------------------
if st.session_state.understanding_stage == "executing":
    understanding = st.session_state.understanding_corrected
    action = st.session_state.pending_action

    # 统一容错：任何 LLM 失败都显示错误并复位状态机，避免后续交互自动重试烧 token
    try:
        if action == "设定评价":
            with st.spinner("正在评价设定文本，请稍候..."):
                agent = SettingFeedbackAgent(client)
                result = agent.run(memory.setting_text, understanding=understanding, reference=get_reference_context(), style=get_style_context())
                st.session_state.feedback_result = result
                record_action(
                    action="设定评价",
                    input_summary=f"设定文本：{len(memory.setting_text)}字",
                    output_summary=result[:100],
                )

        elif action == "集群审议":
            council = EditorCouncilAgent(client)
            with st.status(f"🗳️ 集群审议中：{len(council.editors)} 位编辑并行审阅 → 主编聚合...", expanded=True) as status:
                report = council.run(
                    memory.document_text,
                    understanding=understanding,
                    reference=get_reference_context(),
                    style=get_style_context(),
                )
                st.session_state.council_report = report
                st.session_state.council_doc_hash = get_doc_hash(memory.document_text)
                status.write("✅ 审阅与聚合完成")
                status.update(label=f"集群审议完成：综合评分 {report.overall_score}/10", state="complete")
            record_action(
                action="集群审议",
                input_summary=f"文档：{memory.metadata.get('title', '未命名')}，字数 {memory.word_count()}",
                output_summary=f"综合评分 {report.overall_score}/10 | {len(report.prioritized_issues)} 条优先问题",
            )

        elif action == "生图":
            with st.spinner("正在生成图片提示词..."):
                agent = ImagePromptAgent(client)
                prompts = agent.run(
                    setting_text=memory.selected_text,
                    image_type=image_type,
                    target_model=target_model,
                    count=prompt_count,
                    understanding=understanding,
                    reference=get_reference_context(),
                    style=get_style_context(),
                )
                st.session_state.image_prompts = prompts
                record_action(
                    action="生成图片提示词",
                    input_summary=memory.selected_text[:80],
                    output_summary=f"生成 {len(prompts)} 条提示词",
                )

        elif action == "优化写作":
            with st.spinner("正在优化选中段落并校验..."):
                agent = WritingOptimizer(client, world_wiki=st.session_state.world_wiki)
                result = agent.run(
                    selected_text=memory.selected_text,
                    document_context=memory.document_text,
                    understanding=understanding,
                    reference=get_reference_context(),
                    style=get_style_context(),
                    temperature=temperature,
                )
                st.session_state.optimization_result = result
                record_action(
                    action="优化写作",
                    input_summary=memory.selected_text[:80],
                    output_summary=result.text[:80],
                )

        elif action == "续写":
            with st.spinner("正在续写并校验..."):
                context = memory.get_context_for_continuation()
                agent = ContinuationAgent(client, world_wiki=st.session_state.world_wiki)
                result = agent.run(context, understanding=understanding, reference=get_reference_context(), style=get_style_context(), temperature=temperature)
                st.session_state.continuation_result = result
                record_action(
                    action="续写",
                    input_summary=f"文档末尾上下文：{context[:80]}",
                    output_summary=result.text[:80],
                )

        elif action == "协作续写":
            context = memory.get_context_for_continuation()
            # 启动协作流水线多阶段流程
            st.session_state.collab_mode = "continue"
            st.session_state.collab_context = context
            st.session_state.collab_understanding = understanding
            st.session_state.collab_user_background = ""
            st.session_state.collab_user_plot_guidance = ""
            with st.spinner("🔍 ResearchAgent 正在联网调研..."):
                brief = get_pipeline().run_research(context)
            st.session_state.collab_research_brief = brief
            st.session_state.collab_stage = "research_review"
            # 重置理解对齐状态
            st.session_state.understanding_stage = "idle"
            st.session_state.pending_action = ""
            st.rerun()

        elif action == "协作改写":
            context = (
                f"【整篇文档上下文】\n{memory.document_text}\n\n"
                f"【需要改写的选中段落】\n{memory.selected_text}"
            )
            # 集群审议缓存的改写指导自动注入（若与当前文档匹配）
            council_guidance = get_council_guidance()
            if council_guidance:
                context += f"\n\n【集群审议改写指导】\n{council_guidance}"
            # 启动协作流水线多阶段流程
            st.session_state.collab_mode = "rewrite"
            st.session_state.collab_context = context
            st.session_state.collab_understanding = understanding
            st.session_state.collab_user_background = council_guidance
            st.session_state.collab_user_plot_guidance = ""
            with st.spinner("🔍 ResearchAgent 正在联网调研..."):
                brief = get_pipeline().run_research(context)
            st.session_state.collab_research_brief = brief
            st.session_state.collab_stage = "research_review"
            # 重置理解对齐状态
            st.session_state.understanding_stage = "idle"
            st.session_state.pending_action = ""
            st.rerun()

        # 重置状态
        st.session_state.understanding_stage = "idle"
        st.session_state.pending_action = ""
        st.rerun()
    except Exception as e:
        st.error(f"❌ {action}失败：{e}")
        st.session_state.understanding_stage = "idle"
        st.session_state.pending_action = ""


# -------------------- 协作流水线：调研审阅阶段 --------------------
if st.session_state.collab_stage == "research_review":
    brief = st.session_state.collab_research_brief
    _mode_label = "改写选中段落" if st.session_state.collab_mode == "rewrite" else "续写"
    st.markdown("---")
    st.subheader("🔍 协作阶段一：ResearchAgent 知识简报")
    st.caption(f"当前协作模式：{_mode_label}")

    with st.container(border=True):
        st.markdown(f"**调研主题：** {brief.topic}")
        st.markdown(f"**搜索词：** {', '.join(brief.search_queries)}")
        st.markdown("**硬核知识：**")
        for fact in brief.facts:
            st.markdown(f"- {fact}")
        st.markdown("**现实原型：**")
        for proto in brief.real_world_prototypes:
            st.markdown(f"- {proto}")
        if brief.sources:
            st.caption(f"来源：{', '.join(brief.sources[:5])}")

        st.markdown("##### ✏️ 补充背景说明")
        st.caption("请在下方添加你想补充的背景信息（可留空），将作为 PlotAgent 生成情节纲要的额外参考。")
        if st.session_state.collab_mode == "rewrite" and st.session_state.collab_user_background:
            st.info("🧭 已自动注入集群审议缓存的「改写指导」，可直接编辑。")
        user_bg = st.text_area(
            "背景说明",
            value=st.session_state.collab_user_background,
            height=150,
            key="collab_bg_input",
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("✅ 确认并进入情节编排", type="primary", use_container_width=True):
                st.session_state.collab_user_background = user_bg
                full_context = build_full_context(
                    st.session_state.collab_context, st.session_state.collab_understanding
                )
                try:
                    # 世界推演（可选）：规则为公理、当前状态为初始条件，束搜索推演节拍轨迹
                    sim_text = ""
                    if st.session_state.get("sim_enabled"):
                        with st.spinner("🌐 世界推演中：规则公理 + 初始状态 → 束搜索节拍推演..."):
                            sim_agent = WorldSimulationAgent(client, world_wiki=st.session_state.world_wiki)
                            sim_result = sim_agent.run(
                                full_context,
                                research_brief=brief,
                                user_background=user_bg,
                                reference=get_reference_context(),
                                style=get_style_context(),
                                depth=st.session_state.get("sim_depth", 3),
                                branching=st.session_state.get("sim_branching", 3),
                                beam=st.session_state.get("sim_beam", 2),
                            )
                        st.session_state.collab_simulation = sim_result
                        sim_text = sim_result.to_context()
                    else:
                        st.session_state.collab_simulation = None
                    with st.spinner("📐 PlotAgent 正在编排情节..."):
                        outline = get_pipeline().run_plot(
                            full_context, brief,
                            user_background=user_bg, reference=get_reference_context(), style=get_style_context(),
                            mode=st.session_state.collab_mode,
                            simulation=sim_text,
                        )
                    st.session_state.collab_plot_outline = outline
                    st.session_state.collab_stage = "plot_review"
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 情节编排失败：{e}")
        with col2:
            if st.button("🔄 重新调研", use_container_width=True):
                full_context = build_full_context(
                    st.session_state.collab_context, st.session_state.collab_understanding
                )
                try:
                    with st.spinner("🔍 ResearchAgent 重新调研..."):
                        new_brief = get_pipeline().run_research(full_context)
                    st.session_state.collab_research_brief = new_brief
                    st.session_state.collab_user_background = ""
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 重新调研失败：{e}")
        with col3:
            if st.button("❌ 取消协作", use_container_width=True):
                reset_collab_state()
                st.rerun()


# -------------------- 协作流水线：情节审阅阶段 --------------------
if st.session_state.collab_stage == "plot_review":
    outline = st.session_state.collab_plot_outline
    _mode_label = "改写选中段落" if st.session_state.collab_mode == "rewrite" else "续写"
    st.markdown("---")
    st.subheader("📐 协作阶段二：PlotAgent 情节与风格纲要")
    st.caption(f"当前协作模式：{_mode_label}")
    st.caption("以下各字段均可直接编辑，修改后的内容将作为最终纲要传入 LanguageAgent 生成成文。")

    # 世界推演轨迹（若启用过）：作为 PlotAgent 情节骨架的参考依据展示
    sim_result = st.session_state.get("collab_simulation")
    if sim_result and sim_result.beats:
        with st.expander(
            f"🌐 世界推演轨迹（{sim_result.depth} 拍｜探索 {sim_result.lines_explored} 条世界线，剪枝 {sim_result.lines_pruned} 条）"
        ):
            for i, beat in enumerate(sim_result.beats, 1):
                changes = "；".join(
                    f"{c.character} {c.change_type}={c.value}" for c in beat.state_changes
                ) or "无"
                st.markdown(f"**第{i}拍**（评分 {beat.dramatic_score}/10）：{beat.event.description}")
                st.caption(f"参与者：{'、'.join(beat.event.participants) or '未指明'}｜状态变更：{changes}")

    with st.container(border=True):
        edited_direction = st.text_area(
            "情节走向",
            value=outline.plot_direction,
            height=80,
            key="collab_edit_direction",
        )
        edited_style = st.text_area(
            "风格编排",
            value=outline.style_notes,
            height=60,
            key="collab_edit_style",
        )
        edited_beats_text = st.text_area(
            "场景节拍（每行一条）",
            value="\n".join(outline.scene_beats),
            height=120,
            key="collab_edit_beats",
        )
        edited_chars = st.text_input(
            "涉及人物（逗号分隔）",
            value=", ".join(outline.characters_involved),
            key="collab_edit_chars",
        )

        st.markdown("##### ✏️ 补充情节导引（可选）")
        st.caption("在上方纲要基础上，添加额外指导或修改意见（可留空），将一并传给 LanguageAgent。")
        user_guidance = st.text_area(
            "情节导引",
            value=st.session_state.collab_user_plot_guidance,
            height=100,
            key="collab_guidance_input",
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("✅ 确认并生成成文", type="primary", use_container_width=True):
                # 构建用户编辑后的 PlotOutline
                edited_outline = PlotOutline(
                    plot_direction=edited_direction.strip(),
                    style_notes=edited_style.strip(),
                    scene_beats=[
                        b.strip() for b in edited_beats_text.strip().splitlines() if b.strip()
                    ],
                    characters_involved=[
                        c.strip() for c in edited_chars.split(",") if c.strip()
                    ],
                )
                st.session_state.collab_user_plot_guidance = user_guidance
                st.session_state.collab_plot_outline = edited_outline
                full_context = build_full_context(
                    st.session_state.collab_context, st.session_state.collab_understanding
                )
                brief = st.session_state.collab_research_brief
                try:
                    with st.status("🤝 LanguageAgent 润色成文 + 符号逻辑校验...", expanded=True) as status:
                        status.write("✍️ LanguageAgent 正在撰写...")
                        result = get_pipeline().run_from_plot(
                            full_context,
                            brief,
                            edited_outline,
                            user_plot_guidance=user_guidance,
                            reference=get_reference_context(),
                            style=get_style_context(),
                            mode=st.session_state.collab_mode,
                        )
                        status.write("✅ 完成")
                        status.update(label="成文已生成，等待审阅", state="complete")
                    # 进入成文审阅阶段（可打回触发 Redteam 修改循环）
                    st.session_state.collab_draft = result.draft_text
                    st.session_state.collab_draft_violations = result.violations
                    st.session_state.collab_redteam_report = None
                    st.session_state.collab_revision_count = 0
                    st.session_state.collab_stage = "final_review"
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 成文生成失败：{e}")
        with col2:
            if st.button("🔄 重新编排情节", use_container_width=True):
                full_context = build_full_context(
                    st.session_state.collab_context, st.session_state.collab_understanding
                )
                brief = st.session_state.collab_research_brief
                try:
                    with st.spinner("📐 PlotAgent 重新编排..."):
                        new_outline = get_pipeline().run_plot(
                            full_context, brief,
                            user_background=st.session_state.collab_user_background,
                            reference=get_reference_context(),
                            style=get_style_context(),
                            mode=st.session_state.collab_mode,
                            simulation=get_simulation_context(),
                        )
                    st.session_state.collab_plot_outline = new_outline
                    st.session_state.collab_user_plot_guidance = ""
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 重新编排失败：{e}")
        with col3:
            if st.button("❌ 取消协作", use_container_width=True):
                reset_collab_state()
                st.rerun()


# -------------------- 协作流水线：成文审阅阶段（Redteam 打回循环） --------------------
if st.session_state.collab_stage == "final_review":
    st.markdown("---")
    st.subheader("🧐 协作阶段四：成文审阅")

    with st.container(border=True):
        st.markdown("##### 📝 LanguageAgent 成文")
        st.markdown(st.session_state.collab_draft)

        draft_violations = st.session_state.collab_draft_violations
        if draft_violations:
            st.error(f"⚠️ 符号校验发现 {len(draft_violations)} 处潜在问题")
            render_violations(draft_violations)
        else:
            st.success("✅ 符号校验未发现明显设定矛盾")

        if st.session_state.collab_revision_count > 0:
            st.caption(f"已经历 {st.session_state.collab_revision_count} 轮 Redteam 打回修改")

        report = st.session_state.collab_redteam_report
        if report:
            with st.expander("🛡️ 上一轮 Redteam 审稿报告"):
                if report.user_feedback:
                    st.info(f"📝 **用户打回意见：**\n{report.user_feedback}")
                for issue in report.issues:
                    st.markdown(f"- **[{issue.aspect}]** {issue.description} → {issue.suggestion}")
                if report.revision_plan:
                    st.markdown(f"**总体修改方案：** {report.revision_plan}")

        st.markdown("##### ✏️ 打回意见")
        st.caption("若对成文不满意，请填写打回意见（可留空）。RedteamAgent 将结合意见挑刺并给出修改方案，LanguageAgent 随即按方案修改后再次送审。")
        final_feedback = st.text_area(
            "打回意见",
            value="",
            height=120,
            key="collab_final_feedback_input",
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("✅ 确认采用", type="primary", use_container_width=True):
                result = CollaborativeWritingResult(
                    research_brief=st.session_state.collab_research_brief,
                    plot_outline=st.session_state.collab_plot_outline,
                    draft_text=st.session_state.collab_draft,
                    violations=st.session_state.collab_draft_violations,
                    iterations=1,
                    is_valid=not st.session_state.collab_draft_violations,
                    user_background=st.session_state.collab_user_background,
                    user_plot_guidance=st.session_state.collab_user_plot_guidance,
                    redteam_report=st.session_state.collab_redteam_report,
                    revision_count=st.session_state.collab_revision_count,
                )
                st.session_state.collaborative_result = result
                st.session_state.collab_result_mode = st.session_state.collab_mode
                record_action(
                    action="三智能体协作改写" if st.session_state.collab_mode == "rewrite" else "三智能体协作续写",
                    input_summary=st.session_state.collab_context[:80],
                    output_summary=result.draft_text[:80],
                )
                reset_collab_state()
                st.rerun()
        with col2:
            if st.button("🛡️ 打回并修改", use_container_width=True):
                full_context = build_full_context(
                    st.session_state.collab_context, st.session_state.collab_understanding
                )
                feedback = final_feedback.strip()
                try:
                    with st.status("🛡️ Redteam 挑刺 → LanguageAgent 修改...", expanded=True) as status:
                        status.write("🛡️ RedteamAgent 正在挑刺...")
                        pipeline = get_pipeline()
                        rt_report = pipeline.run_redteam(
                            full_context,
                            st.session_state.collab_draft,
                            user_feedback=feedback,
                            reference=get_reference_context(),
                            style=get_style_context(),
                        )
                        status.write("✍️ LanguageAgent 正在按意见修改...")
                        new_draft, new_violations = pipeline.run_revise(
                            full_context,
                            st.session_state.collab_draft,
                            rt_report,
                            user_feedback=feedback,
                            reference=get_reference_context(),
                            style=get_style_context(),
                        )
                        status.update(label="修改完成，等待再次审阅", state="complete")
                    st.session_state.collab_draft = new_draft
                    st.session_state.collab_draft_violations = new_violations
                    st.session_state.collab_redteam_report = rt_report
                    st.session_state.collab_revision_count += 1
                    record_action(
                        action="Redteam 打回修改",
                        input_summary=feedback[:80] or "（无打回意见）",
                        output_summary=new_draft[:80],
                    )
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 打回修改失败：{e}")
        with col3:
            if st.button("❌ 取消协作", use_container_width=True):
                reset_collab_state()
                st.rerun()


# -------------------- 共创续写：对话式共创页面 --------------------
if st.session_state.cocreation_stage == "active":
    session = st.session_state.cocreation_session
    if session is None:
        reset_cocreation_state()
        st.rerun()
    st.markdown("---")
    st.subheader("🌀 共创续写")
    st.caption(
        "问答周期：输入走向提示词 → 三智能体协作成文 → 可编辑文段"
        "（编辑将在后台记录并纳入后续上下文）→ 输入下一提示。"
    )

    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button("➕ 全部追加到文档", use_container_width=True, disabled=(not session.turns)):
            story = session.story_text()
            if story.strip():
                memory.append_text(story)
                sync_editor_widget()
                record_action(
                    action="共创续写追加到文档",
                    input_summary=f"{len(session.turns)} 轮共创文段",
                    output_summary=story[:80],
                )
                st.success("已追加到文档末尾")
                st.rerun()
    with col2:
        if st.button("🗑️ 清空会话", use_container_width=True, disabled=(not session.turns)):
            st.session_state.cocreation_session = CoCreationSession(base_context=memory.document_text)
            st.rerun()
    with col3:
        if st.button("❌ 退出共创", use_container_width=True):
            reset_cocreation_state()
            st.rerun()

    # 历史问答：用户提示 → 成文（可编辑）
    for turn in session.turns:
        with st.chat_message("user"):
            st.markdown(turn.user_prompt)
        with st.chat_message("assistant"):
            if turn.is_edited:
                st.caption("✏️ 已经你编辑（后续创作以此版为准）")
            st.markdown(turn.final_text)
            if turn.violations:
                st.warning(
                    f"⚠️ 符号校验发现 {len(turn.violations)} 处潜在问题："
                    + "；".join(v.type for v in turn.violations)
                )
            with st.expander("✏️ 编辑此文段"):
                edited = st.text_area(
                    "修改文段",
                    value=turn.final_text,
                    height=200,
                    key=f"cocreation_edit_{turn.turn_index}",
                )
                if st.button("💾 保存修改", key=f"cocreation_save_{turn.turn_index}", use_container_width=True):
                    if session.record_edit(turn.turn_index, edited):
                        record_action(
                            action="共创文段编辑",
                            input_summary=f"第{turn.turn_index}轮：{turn.user_prompt[:40]}",
                            output_summary=edited.strip()[:80],
                        )
                        st.success("修改已记录，将纳入后续上下文")
                        st.rerun()
                    else:
                        st.info("内容未变化，无需记录")
            if turn.turn_index == len(session.turns):
                if st.button("🔄 重新生成本段", key=f"cocreation_regen_{turn.turn_index}", use_container_width=True):
                    try:
                        context = session.build_context()
                        pipeline = get_pipeline()
                        with st.status("🤝 三智能体重新成文中...", expanded=True) as status:
                            status.write("🔍 ResearchAgent 正在调研...")
                            brief = pipeline.run_research(context)
                            status.write("📐 PlotAgent 正在编排情节...")
                            outline = pipeline.run_plot(
                                context, brief,
                                user_background=turn.user_prompt,
                                reference=get_reference_context(), style=get_style_context(),
                            )
                            status.write("✍️ LanguageAgent 正在润色成文...")
                            result = pipeline.run_from_plot(
                                context, brief, outline,
                                user_plot_guidance=turn.user_prompt,
                                reference=get_reference_context(), style=get_style_context(),
                            )
                            status.update(label="本段已重新生成", state="complete")
                        session.replace_generated(turn.turn_index, result.draft_text, violations=result.violations)
                        record_action(
                            action="共创文段重生成",
                            input_summary=f"第{turn.turn_index}轮走向：{turn.user_prompt[:60]}",
                            output_summary=result.draft_text[:80],
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ 重新生成失败：{e}")

    # 新一轮走向提示
    user_prompt = st.chat_input("输入本段走向提示词，例如：让主角在雾中遭遇追兵")
    if user_prompt and user_prompt.strip():
        prompt = user_prompt.strip()
        try:
            context = session.build_context()
            pipeline = get_pipeline()
            with st.status("🤝 三智能体协作成文中...", expanded=True) as status:
                status.write("🔍 ResearchAgent 正在调研...")
                brief = pipeline.run_research(context)
                status.write("📐 PlotAgent 正在编排情节...")
                outline = pipeline.run_plot(
                    context, brief,
                    user_background=prompt,
                    reference=get_reference_context(), style=get_style_context(),
                )
                status.write("✍️ LanguageAgent 正在润色成文...")
                result = pipeline.run_from_plot(
                    context, brief, outline,
                    user_plot_guidance=prompt,
                    reference=get_reference_context(), style=get_style_context(),
                )
                status.update(label="成文已生成", state="complete")
            turn = session.add_turn(prompt, result.draft_text, violations=result.violations)
            record_action(
                action="共创续写",
                input_summary=f"第{turn.turn_index}轮走向：{prompt[:60]}",
                output_summary=result.draft_text[:80],
            )
            st.rerun()
        except Exception as e:
            st.error(f"❌ 共创成文失败：{e}")


# -------------------- 世界wiki UI --------------------
if st.session_state.world_wiki_stage == "generating":
    st.markdown("---")
    st.subheader("📖 自动总结世界wiki")
    st.caption("将基于「02 设定甲板」的设定文本摄入生成维基百科式世界wiki：概况主页 + 角色/地点/规则/科技等页面，含信息框与交叉引用。")
    st.caption("长文档自动启用多智能体摄入（规划 → 并行撰写 → 主编聚合），每页长条目，耗时较长属正常。")
    if st.button("✅ 开始生成", type="primary"):
        try:
            with st.status("📖 正在摄入设定文本，生成世界wiki...", expanded=True) as status:
                wb_result = get_wiki_agent().generate(
                    memory.setting_text,
                    progress=lambda text: status.write(text),
                )
                st.session_state.world_wiki = wb_result
                memory.world_wiki = wb_result
                record_action(
                    action="生成世界wiki",
                    input_summary=f"设定文本：{len(memory.setting_text)}字",
                    output_summary=f"v{wb_result.version} | {wb_result.stats()['pages']}页",
                )
                status.update(label=f"摄入完成：{wb_result.stats()['pages']}页", state="complete")
            st.session_state.world_wiki_stage = "idle"
            st.rerun()
        except Exception as e:
            st.error(f"❌ 世界wiki 摄入失败：{e}")
            st.session_state.world_wiki_stage = "idle"
    if st.button("❌ 取消"):
        st.session_state.world_wiki_stage = "idle"
        st.rerun()


if st.session_state.world_wiki_stage == "editing":
    st.markdown("---")
    st.subheader("✏️ 浏览与编辑世界wiki")
    wb = st.session_state.world_wiki
    if wb is None:
        st.warning("世界wiki为空，请先生成。")
        st.session_state.world_wiki_stage = "idle"
        st.rerun()
    else:
        st.caption(f"《{wb.title}》 v{wb.version} · {wb.stats()['pages']}页")
        tab_pages, tab_browse, tab_md = st.tabs(["📝 页面编辑", "📄 Markdown 浏览", "✍️ Markdown 编辑"])

        # --- 页面编辑 ---
        with tab_pages:
            sel_cat = st.selectbox("类别", options=WIKI_CATEGORIES, key="wiki_edit_cat")
            cat_pages = wb.pages_by_category(sel_cat)
            page_options = [p.title for p in cat_pages]
            sel_title = st.selectbox("页面", options=page_options, key="wiki_edit_page") if page_options else None
            page = wb.find_by_title(sel_title) if sel_title else None

            if page is not None:
                box_lines = "\n".join(
                    f"{k}：{', '.join(str(x) for x in v) if isinstance(v, list) else v}"
                    for k, v in page.infobox.items()
                )
                edited_title = st.text_input("标题", value=page.title, key="wiki_page_title")
                edited_box = st.text_area(
                    "信息框（每行一条「键：值」，列表值用逗号分隔）",
                    value=box_lines,
                    height=120,
                    key="wiki_page_box",
                    placeholder="角色页示例：\nspecies：蚀雾者\nstatus：存活\nabilities：操控雾气，雾中隐身\ngoals：寻找苏晚",
                )
                edited_content = st.text_area("正文（Markdown）", value=page.content, height=260, key="wiki_page_content")
                edited_links = st.text_input("交叉链接（逗号分隔的页面标题）", value=", ".join(page.links), key="wiki_page_links")

                col1, col2 = st.columns(2)
                with col1:
                    if st.button("💾 保存本页", type="primary", use_container_width=True):
                        new_box = {}
                        for line in edited_box.strip().splitlines():
                            if "：" in line:
                                k, v = line.split("：", 1)
                            elif ":" in line:
                                k, v = line.split(":", 1)
                            else:
                                continue
                            k, v = k.strip(), v.strip()
                            if not k:
                                continue
                            new_box[k] = [x.strip() for x in v.replace("，", ",").split(",") if x.strip()] if ("," in v or "，" in v) else v
                        wb.upsert_page(WikiPage(
                            page_id=page.normalized_id(),
                            title=edited_title.strip() or page.title,
                            category=page.category,
                            infobox=new_box,
                            content=edited_content,
                            links=[x.strip() for x in edited_links.replace("，", ",").split(",") if x.strip()],
                        ))
                        wb.log_entry(f"edit | 人工编辑页面「{page.title}」")
                        memory.world_wiki = wb
                        st.success("已保存")
                        st.rerun()
                with col2:
                    if st.button("🗑️ 删除本页", use_container_width=True):
                        wb.remove_page(page.normalized_id())
                        wb.log_entry(f"edit | 删除页面「{page.title}」")
                        memory.world_wiki = wb
                        st.rerun()
            else:
                st.info("该类别下暂无页面，可在下方新建。")

            st.markdown("##### ➕ 新建页面")
            new_page_title = st.text_input("新页标题", key="wiki_new_title")
            new_page_cat = st.selectbox("新页类别", options=WIKI_CATEGORIES, key="wiki_new_cat")
            if st.button("➕ 新建页面") and new_page_title.strip():
                wb.upsert_page(WikiPage(title=new_page_title.strip(), category=new_page_cat))
                wb.log_entry(f"edit | 新建页面「{new_page_title.strip()}」（{new_page_cat}）")
                memory.world_wiki = wb
                st.rerun()

        # --- Markdown 浏览 ---
        with tab_browse:
            st.markdown(wb.index_markdown())
            for category in WIKI_CATEGORIES:
                for p in wb.pages_by_category(category):
                    with st.expander(f"[{p.category}] {p.title}"):
                        st.markdown(p.content or "（暂无内容）")
                        if p.links:
                            st.caption(f"交叉链接：{'、'.join(p.links)}")

        # --- Markdown 编辑 ---
        with tab_md:
            st.caption(
                "整本 wiki 的 Markdown 源码，可直接修改后保存。"
                "注意：从此处删除的页面块将被移除；目录区由系统自动重建，手工改动无效。"
            )
            md_text = st.text_area("Markdown 源码", value=wb.to_markdown_editable(), height=500, key="wiki_md_source")
            if st.button("💾 保存并解析", type="primary"):
                try:
                    new_wiki = WorldWiki.from_markdown_editable(md_text, title=wb.title)
                    new_wiki.version = wb.version + 1
                    new_wiki.log = list(wb.log)
                    new_wiki.log_entry("edit | 人工 Markdown 整本编辑")
                    st.session_state.world_wiki = new_wiki
                    memory.world_wiki = new_wiki
                    record_action(
                        action="世界wiki Markdown 编辑",
                        input_summary=f"整本编辑，{len(new_wiki.pages)} 页",
                        output_summary=f"v{new_wiki.version}",
                    )
                    st.success(f"解析成功：共 {len(new_wiki.pages)} 页")
                    st.rerun()
                except ValueError as e:
                    st.error(f"解析失败，已保留原 wiki：{e}")

        st.markdown("---")
        if st.button("✅ 完成", type="primary"):
            memory.world_wiki = wb
            st.session_state.world_wiki_stage = "idle"
            st.rerun()


if st.session_state.world_wiki_stage == "chatting":
    st.markdown("---")
    st.subheader("💬 对话维护世界wiki")
    wb = st.session_state.world_wiki
    if wb is not None:
        with st.expander("🌐 当前 wiki 目录"):
            st.markdown(wb.index_markdown())
    else:
        st.info("尚无世界wiki，将根据你的指令与文档从零创建。")

    # 展示对话历史
    for msg in st.session_state.world_wiki_chat_history:
        if msg["role"] == "user":
            st.chat_message("user").write(msg["content"])
        else:
            st.chat_message("assistant").write(msg["content"])

    user_input = st.chat_input("输入维护指令，例如：把林朔的状态改为失踪，并为「雾核」新建一页科技条目")
    if user_input:
        st.session_state.world_wiki_chat_history.append({"role": "user", "content": user_input})
        try:
            with st.spinner("📖 正在维护世界wiki..."):
                agent = get_wiki_agent()
                if wb is not None:
                    new_wb, changed = agent.refine(wb, user_input)
                else:
                    # 没有 wiki 时，先摄入再维护（摄入只读设定文本）
                    if memory.setting_text.strip():
                        new_wb = agent.generate(memory.setting_text)
                        new_wb, changed = agent.refine(new_wb, user_input)
                    else:
                        new_wb, changed = None, []
                if new_wb and changed:
                    st.session_state.world_wiki = new_wb
                    memory.world_wiki = new_wb
                    reply = f"✅ 已更新 {len(changed)} 页：{'、'.join(changed[:8])}"
                elif new_wb:
                    reply = "（本轮未产生页面变更，可换个说法再试）"
                else:
                    reply = "⚠️ 维护失败，请重试。"
        except Exception as e:
            reply = f"⚠️ 维护出错：{e}"
        st.session_state.world_wiki_chat_history.append({"role": "assistant", "content": reply})
        record_action(
            action="对话维护世界wiki",
            input_summary=user_input[:80],
            output_summary=reply,
        )
        st.rerun()

    if st.button("❌ 退出对话"):
        st.session_state.world_wiki_stage = "idle"
        st.rerun()


if st.session_state.world_wiki_stage == "linting":
    st.markdown("---")
    st.subheader("🩺 世界wiki 体检")
    wb = st.session_state.world_wiki
    st.checkbox("深度体检（整本逐字检查，更慢更费 token）", key="wiki_lint_deep")
    mode = "deep" if st.session_state.wiki_lint_deep else "fast"
    # 报告缓存：仅进入阶段/点「重新体检」/切换模式时调 LLM，退出与其他交互不重复扣费
    report = st.session_state.get("wiki_lint_report")
    report_key = st.session_state.get("wiki_lint_version", (-1, ""))
    if report is None or report_key != (wb.version, mode):
        try:
            with st.spinner("🩺 正在健康检查（孤立页/缺页/交叉引用/矛盾）..."):
                report = get_wiki_agent().lint_full(wb) if mode == "deep" else get_wiki_agent().lint(wb)
            st.session_state.wiki_lint_report = report
            st.session_state.wiki_lint_version = (wb.version, mode)
            record_action(
                action="世界wiki体检",
                input_summary=f"v{wb.version} · {wb.stats()['pages']}页 · {mode}",
                output_summary=f"{len(report.issues)} 条问题",
            )
        except Exception as e:
            st.error(f"❌ 体检失败：{e}")
            st.session_state.wiki_lint_report = None
            report = None
    if report is not None:
        if report.summary:
            st.info(f"总体评价：{report.summary}")
        if report.issues:
            queue = st.session_state.wiki_fix_queue
            queued_keys = {(q["page_title"], q["issue"]) for q in queue}
            st.caption("点击「➕ 排入队列」收集要修复的问题，最后点「🛠️ 统一修复」一次完成（省 token）。")
            for i, issue in enumerate(report.issues):
                with st.container(border=True):
                    st.markdown(f"**{issue.page_title or '全局'}** — {issue.issue}")
                    st.caption(f"建议：{issue.suggestion}")
                    is_queued = (issue.page_title, issue.issue) in queued_keys
                    if st.button(
                        "✅ 已排队（点击取消）" if is_queued else "➕ 排入队列",
                        key=f"lint_fix_{i}",
                        use_container_width=True,
                    ):
                        if is_queued:
                            st.session_state.wiki_fix_queue = [
                                q for q in queue
                                if (q["page_title"], q["issue"]) != (issue.page_title, issue.issue)
                            ]
                        else:
                            queue.append({
                                "page_title": issue.page_title,
                                "issue": issue.issue,
                                "suggestion": issue.suggestion,
                            })
                        st.rerun()

            # 修复队列：统一修复 / 清空
            queue = st.session_state.wiki_fix_queue
            if queue:
                st.markdown(f"##### 🛠️ 修复队列（{len(queue)} 条）")
                for q in queue:
                    st.caption(f"- {q['page_title'] or '全局'}：{q['issue'][:50]}")
                qcol1, qcol2 = st.columns(2)
                with qcol1:
                    if st.button("🛠️ 统一修复", type="primary", use_container_width=True, key="lint_fix_run"):
                        try:
                            with st.spinner(f"🛠️ 维护 Agent 正在统一修复 {len(queue)} 条问题..."):
                                new_wb, changed, deleted = get_wiki_agent().fix_lint_issues(
                                    wb, [LintIssue(**q) for q in queue]
                                )
                            st.session_state.world_wiki = new_wb
                            memory.world_wiki = new_wb
                            parts = []
                            if changed:
                                parts.append(f"更新 {len(changed)} 页：{'、'.join(changed[:6])}")
                            if deleted:
                                parts.append(f"删除 {len(deleted)} 页：{'、'.join(deleted[:6])}")
                            summary = "；".join(parts) or "未产生页面变更"
                            st.session_state.wiki_fix_queue = []
                            record_action(
                                action="体检统一修复",
                                input_summary=f"{len(queue)} 条问题",
                                output_summary=summary,
                            )
                            st.success(f"✅ 统一修复完成：{summary}")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ 统一修复失败：{e}")
                with qcol2:
                    if st.button("🗑️ 清空队列", use_container_width=True, key="lint_fix_clear"):
                        st.session_state.wiki_fix_queue = []
                        st.rerun()
        else:
            st.success("✅ 未发现健康问题")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔄 重新体检", use_container_width=True):
            st.session_state.wiki_lint_report = None
            st.rerun()
    with col2:
        if st.button("✅ 完成", type="primary", use_container_width=True):
            st.session_state.world_wiki_stage = "idle"
            st.rerun()


if st.session_state.world_wiki_stage == "intervening":
    st.markdown("---")
    st.subheader("⚡ 天意干预（设定直出）")
    st.caption(
        "设定文本作为不可违背的「天意」注入世界wiki：冲突卡片以设定为准改写，未涉及的卡片原样保留。"
        "文本默认取自「02 设定甲板」，可现场修改（执行时自动存回设定甲板）；也可上传设定文件。"
    )
    st.caption("长文本将启用多智能体处理（规划 → 并行撰写 → 主编聚合），耗时较长属正常。")

    decree_text = st.text_area(
        "设定文本",
        value=memory.setting_text,
        height=300,
        key="intervene_text",
        placeholder="在此粘贴或编辑设定（角色、规则、科技、组织……系统性的设定集）",
    )
    uploaded_decree = st.file_uploader(
        "或上传设定文件（.txt / .md / .docx）",
        type=["txt", "md", "docx"],
        key="intervene_upload",
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button("⚡ 设定直出（执行天意）", type="primary", use_container_width=True):
            text = decree_text.strip()
            if uploaded_decree is not None:
                try:
                    if uploaded_decree.name.endswith(".docx"):
                        text = DocxIO.read_docx(uploaded_decree.getvalue())
                    else:
                        text = uploaded_decree.getvalue().decode("utf-8")
                except Exception as e:
                    st.error(f"❌ 文件读取失败：{e}")
                    text = ""
            if not text.strip():
                st.warning("设定文本为空，请先填写或上传。")
            else:
                # 编辑后的文本自动存回设定甲板（单一事实来源）
                if text != memory.setting_text:
                    memory.update_setting_text(text)
                    sync_setting_editor_widget()
                try:
                    with st.status("⚡ 天意干预进行中...", expanded=True) as status:
                        new_wb, changed = get_wiki_agent().intervene(
                            st.session_state.world_wiki,
                            text,
                            progress=lambda t: status.write(t),
                        )
                        status.update(label=f"天意已降：变更 {len(changed)} 页", state="complete")
                    st.session_state.world_wiki = new_wb
                    memory.world_wiki = new_wb
                    record_action(
                        action="天意干预（设定直出）",
                        input_summary=f"设定文本 {len(text)} 字",
                        output_summary=f"变更 {len(changed)} 页：{'、'.join(changed[:8])}" if changed else "无页面变更",
                    )
                    st.session_state.world_wiki_stage = "idle"
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ 天意干预失败：{e}")
                    st.session_state.world_wiki_stage = "idle"
    with col2:
        if st.button("❌ 取消", use_container_width=True, key="intervene_cancel"):
            st.session_state.world_wiki_stage = "idle"
            st.rerun()


# -------------------- 同人模式 UI --------------------
if st.session_state.reference_stage == "retrieving":
    st.markdown("---")
    st.subheader("🔍 检索参考作品")
    st.caption("输入原著作品名，Agent 将联网检索其设定并提炼为参考作品。")
    work_title = st.text_input("作品名称", key="ref_work_title")
    work_hint = st.text_input("补充提示（作者/版本等，可选）", key="ref_work_hint")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("✅ 开始检索", type="primary", use_container_width=True, key="ref_retrieve_start"):
            if not work_title.strip():
                st.warning("请输入作品名称。")
            else:
                try:
                    with st.spinner("🔍 正在检索作品设定..."):
                        agent = ReferenceAgent(client)
                        ref_result = agent.retrieve(work_title.strip(), hint=work_hint.strip())
                except Exception as e:
                    st.error(f"检索失败：{e}")
                else:
                    st.session_state.reference_work = ref_result
                    memory.reference_work = ref_result
                    record_action(
                        action="检索参考作品",
                        input_summary=work_title.strip()[:80],
                        output_summary=f"{ref_result.title} | {len(ref_result.characters)}人物 | {len(ref_result.world_rules)}规则",
                    )
                    st.session_state.reference_stage = "idle"
                    st.rerun()
    with col2:
        if st.button("❌ 取消", use_container_width=True, key="ref_retrieve_cancel"):
            st.session_state.reference_stage = "idle"
            st.rerun()

if st.session_state.reference_stage == "extracting":
    st.markdown("---")
    st.subheader("📎 从文本提炼参考作品")
    st.caption("粘贴原著的描述文本（如百科词条、设定集），Agent 将提炼为结构化参考作品。")
    extract_text = st.text_area("原著描述文本", height=200, key="ref_extract_text")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("✅ 提炼", type="primary", use_container_width=True, key="ref_extract_start"):
            if not extract_text.strip():
                st.warning("请粘贴文本。")
            else:
                try:
                    with st.spinner("📎 正在提炼作品设定..."):
                        agent = ReferenceAgent(client)
                        ref_result = agent.extract(extract_text)
                except Exception as e:
                    st.error(f"提炼失败：{e}")
                else:
                    st.session_state.reference_work = ref_result
                    memory.reference_work = ref_result
                    record_action(
                        action="提炼参考作品",
                        input_summary=extract_text.strip()[:80],
                        output_summary=f"{ref_result.title} | {len(ref_result.characters)}人物",
                    )
                    st.session_state.reference_stage = "idle"
                    st.rerun()
    with col2:
        if st.button("❌ 取消", use_container_width=True, key="ref_extract_cancel"):
            st.session_state.reference_stage = "idle"
            st.rerun()

if st.session_state.reference_stage == "editing":
    st.markdown("---")
    st.subheader("📝 编辑参考作品")
    # 在暂存副本上编辑，「取消」可完整撤销（不污染 memory 中的对象）
    if st.session_state.get("reference_draft") is None:
        base = st.session_state.reference_work or ReferenceWork(title="新建参考作品")
        st.session_state.reference_draft = base.model_copy(deep=True)
    ref = st.session_state.reference_draft

    edited_title = st.text_input("标题", value=ref.title, key="ref_edit_title")
    edited_author = st.text_input("作者/出处", value=ref.author, key="ref_edit_author")
    edited_genre = st.text_input("题材", value=ref.genre, key="ref_edit_genre")
    edited_summary = st.text_area("剧情梗概", value=ref.summary, height=100, key="ref_edit_summary")
    edited_tone = st.text_input("风格基调", value=ref.tone, key="ref_edit_tone")
    ref.title = edited_title
    ref.author = edited_author
    ref.genre = edited_genre
    ref.summary = edited_summary
    ref.tone = edited_tone

    st.markdown("##### 主要人物")
    for i, char in enumerate(ref.characters):
        with st.container(border=True):
            c_name = st.text_input(f"姓名 #{i}", value=char.name, key=f"ref_ch_name_{i}")
            c_species = st.text_input(f"种族 #{i}", value=char.species, key=f"ref_ch_species_{i}")
            c_desc = st.text_input(f"描述 #{i}", value=char.description, key=f"ref_ch_desc_{i}")
            if st.button("🗑️ 删除", key=f"ref_ch_del_{i}"):
                ref.characters.pop(i)
                st.rerun()
            char.name = c_name
            char.species = c_species
            char.description = c_desc
    new_char_name = st.text_input("新角色姓名", key="ref_new_char_name")
    if st.button("➕ 添加角色", key="ref_add_char") and new_char_name.strip():
        ref.characters.append(Character(name=new_char_name.strip()))
        st.rerun()

    st.markdown("##### 世界观规则")
    for i, rule in enumerate(ref.world_rules):
        with st.container(border=True):
            r_desc = st.text_area(f"规则 #{i}", value=rule.description, height=60, key=f"ref_rule_desc_{i}")
            if st.button("🗑️ 删除", key=f"ref_rule_del_{i}"):
                ref.world_rules.pop(i)
                st.rerun()
            rule.description = r_desc
    new_rule_desc = st.text_input("新规则描述", key="ref_new_rule_desc")
    if st.button("➕ 添加规则", key="ref_add_rule") and new_rule_desc.strip():
        ref.world_rules.append(WorldRule(description=new_rule_desc.strip()))
        st.rerun()

    col1, col2 = st.columns(2)
    with col1:
        if st.button("✅ 完成编辑", type="primary", use_container_width=True, key="ref_edit_finish"):
            st.session_state.reference_work = ref
            memory.reference_work = ref
            st.session_state.reference_draft = None
            st.session_state.reference_stage = "idle"
            st.rerun()
    with col2:
        if st.button("❌ 取消", use_container_width=True, key="ref_edit_cancel"):
            st.session_state.reference_draft = None
            st.session_state.reference_stage = "idle"
            st.rerun()


# -------------------- 二重身 UI --------------------
if st.session_state.style_stage == "distilling":
    st.markdown("---")
    st.subheader("🥃 蒸馏写作风格")
    st.caption("提供文档与作者名，蒸馏出写作风格 skill（同作者覆盖更新）。")
    distill_author = st.text_input("作者名（或「我的风格」等自定义标签）", key="distill_author")
    distill_source = st.radio("文档来源", options=["当前文档", "选中段落"], key="distill_source")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("✅ 开始蒸馏", type="primary", use_container_width=True, key="style_distill_start"):
            if not distill_author.strip():
                st.warning("请输入作者名。")
            else:
                src_text = memory.document_text if distill_source == "当前文档" else memory.selected_text
                if not src_text.strip():
                    st.warning("来源文档为空，请先准备内容。")
                else:
                    try:
                        with st.spinner("🥃 正在蒸馏写作风格..."):
                            agent = DistillationAgent(client)
                            skill = agent.distill(
                                src_text, distill_author.strip(),
                                source_note=distill_source,
                            )
                        STYLE_STORE.save(skill)
                        st.session_state.active_style_author = skill.author
                        record_action(
                            action="蒸馏写作风格",
                            input_summary=f"{distill_author.strip()} | {distill_source} | {len(src_text)}字",
                            output_summary=skill.style_summary[:60],
                        )
                        st.session_state.style_stage = "idle"
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ 蒸馏失败：{e}")
    with col2:
        if st.button("❌ 取消", use_container_width=True, key="style_distill_cancel"):
            st.session_state.style_stage = "idle"
            st.rerun()

if st.session_state.style_stage == "viewing":
    st.markdown("---")
    st.subheader("📋 当前激活风格")
    _skill = STYLE_STORE.load(st.session_state.active_style_author) if st.session_state.active_style_author else None
    if _skill is None:
        st.warning("未找到激活的风格 skill。")
        st.session_state.style_stage = "idle"
        st.rerun()
    else:
        st.markdown(DistillationAgent.to_context(_skill))
    if st.button("❌ 关闭", use_container_width=True, key="style_view_close"):
        st.session_state.style_stage = "idle"
        st.rerun()


# -------------------- 02 // 结果甲板 --------------------
if any([
    st.session_state.feedback_result,
    st.session_state.image_prompts,
    st.session_state.optimization_result,
    st.session_state.continuation_result,
    st.session_state.collaborative_result,
    st.session_state.council_report,
]):
    deck_header(st, "03", "结果甲板", "RESULTS DECK")

if st.session_state.feedback_result:
    st.markdown("---")
    st.subheader("📝 设定评价")
    st.markdown(st.session_state.feedback_result)
    st.download_button(
        "下载评价",
        data=st.session_state.feedback_result,
        file_name="setting_feedback.md",
        mime="text/markdown",
    )

council_report = st.session_state.council_report
if council_report:
    st.markdown("---")
    st.subheader("🗳️ 集群审议报告")
    _council_stale = st.session_state.council_doc_hash != get_doc_hash(memory.document_text)
    if _council_stale:
        st.caption("⚠️ 文档已修改，本报告基于旧版本文本；可点击下方「重新审议」更新。")
    else:
        st.caption("报告已缓存；其「改写指导」将在启动协作改写时自动注入。")

    with st.container(border=True):
        mcol1, mcol2 = st.columns([1, 3])
        mcol1.metric("综合评分", f"{council_report.overall_score}/10")
        mcol2.markdown(f"**综合评价：** {council_report.overall_assessment}")

    if council_report.key_strengths:
        with st.expander("👍 关键优点（跨编辑共识）", expanded=False):
            for s in council_report.key_strengths:
                st.markdown(f"- {s}")

    if council_report.prioritized_issues:
        with st.expander(f"🔧 优先解决问题（{len(council_report.prioritized_issues)} 条）", expanded=True):
            for issue in council_report.prioritized_issues:
                st.markdown(f"- **[{issue.aspect}]** {issue.description} → {issue.suggestion}")

    if council_report.revision_guidance:
        with st.container(border=True):
            st.markdown("##### 🧭 改写指导（已缓存）")
            st.caption("启动「三智能体协作改写」时，本指导将自动作为背景说明注入流水线。")
            st.markdown(council_report.revision_guidance)

    with st.expander(f"📝 各编辑审阅详情（{len(council_report.editor_reviews)} 位）"):
        for r in council_report.editor_reviews:
            st.markdown(f"**{r.editor_role}**（{r.aspect}，{r.score}/10）：{r.overall_assessment}")
            for issue in r.issues:
                st.markdown(f"- [{issue.aspect}] {issue.description} → {issue.suggestion}")
            st.markdown("---")

    ccol1, ccol2 = st.columns(2)
    with ccol1:
        if st.button("🔄 重新审议", key="council_rerun", use_container_width=True):
            start_understanding("集群审议")
    with ccol2:
        st.download_button(
            "下载审议报告",
            data=_council_json_cached(st.session_state.council_doc_hash),
            file_name="council_report.json",
            mime="application/json",
        )

if st.session_state.image_prompts:
    st.markdown("---")
    st.subheader("🎨 图片提示词")
    for i, prompt in enumerate(st.session_state.image_prompts, 1):
        with st.container(border=True):
            st.markdown(f"**#{i}** · 风格：{prompt.style_notes or '无'} · 比例：{prompt.aspect_ratio}")
            st.code(prompt.prompt, language="text")
            if prompt.negative_prompt:
                st.caption(f"反向提示词：{prompt.negative_prompt}")

opt_result = st.session_state.optimization_result
if opt_result:
    st.markdown("---")
    st.subheader("✨ 优化结果")
    st.markdown(opt_result.text)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔄 替换原文"):
            if memory.replace_selection(opt_result.text):
                sync_editor_widget()
                st.success("已替换原文")
                st.rerun()
            elif memory.count_selection() > 1:
                st.warning("选中段落在文档中出现多次，无法唯一定位。请扩大选区（多复制一些上下文）后重试。")
            else:
                st.error("替换失败：原文中未找到选中段落。请重新复制原段落到「选中段落」框。")
    with col2:
        st.download_button(
            "下载优化结果",
            data=opt_result.text,
            file_name="optimized_text.md",
            mime="text/markdown",
        )

    if not opt_result.is_valid:
        st.error(f"⚠️ 发现 {len(opt_result.violations)} 处潜在问题")
        render_violations(opt_result.violations)

cont_result = st.session_state.continuation_result
if cont_result:
    st.markdown("---")
    st.subheader("📖 续写结果")
    st.markdown(cont_result.text)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("➕ 追加到文档"):
            memory.append_text(cont_result.text)
            sync_editor_widget()
            st.success("已追加到文档末尾")
            st.rerun()
    with col2:
        st.download_button(
            "下载续写结果",
            data=cont_result.text,
            file_name="continuation.md",
            mime="text/markdown",
        )

    st.caption(f"Reflection 迭代次数：{cont_result.iterations}")
    if cont_result.is_valid:
        st.success("✅ 未发现明显设定矛盾")
    else:
        st.error(f"⚠️ 发现 {len(cont_result.violations)} 处潜在问题")
        render_violations(cont_result.violations)

collab_result = st.session_state.collaborative_result
if collab_result:
    _is_rewrite_result = st.session_state.get("collab_result_mode", "continue") == "rewrite"
    st.markdown("---")
    st.subheader("🤝 三智能体协作改写结果" if _is_rewrite_result else "🤝 三智能体协作续写结果")

    with st.expander("🔍 阶段一：ResearchAgent 知识简报"):
        st.markdown(f"**调研主题：** {collab_result.research_brief.topic}")
        st.markdown(f"**搜索词：** {', '.join(collab_result.research_brief.search_queries)}")
        st.markdown("**硬核知识：**")
        for fact in collab_result.research_brief.facts:
            st.markdown(f"- {fact}")
        st.markdown("**现实原型：**")
        for proto in collab_result.research_brief.real_world_prototypes:
            st.markdown(f"- {proto}")
        if collab_result.research_brief.sources:
            st.caption(f"来源：{', '.join(collab_result.research_brief.sources[:5])}")
        if collab_result.user_background:
            st.info(f"📝 **用户补充的背景说明：**\n{collab_result.user_background}")

    with st.expander("📐 阶段二：PlotAgent 情节与风格纲要"):
        st.markdown(f"**情节走向：** {collab_result.plot_outline.plot_direction}")
        st.markdown(f"**风格编排：** {collab_result.plot_outline.style_notes}")
        st.markdown("**场景节拍：**")
        for beat in collab_result.plot_outline.scene_beats:
            st.markdown(f"- {beat}")
        if collab_result.plot_outline.characters_involved:
            st.caption(f"涉及人物：{', '.join(collab_result.plot_outline.characters_involved)}")
        if collab_result.user_plot_guidance:
            st.info(f"📝 **用户补充的情节导引：**\n{collab_result.user_plot_guidance}")

    st.markdown("**📝 阶段三：LanguageAgent 最终成文**")
    st.markdown(collab_result.draft_text)
    if _is_rewrite_result and memory.selected_text:
        with st.expander("📄 原选中段落（对照）"):
            st.markdown(memory.selected_text)
    if collab_result.revision_count > 0:
        st.caption(f"经 {collab_result.revision_count} 轮 Redteam 打回修改后采用")

    if collab_result.redteam_report:
        with st.expander("🛡️ 阶段四：Redteam 审稿记录"):
            rt = collab_result.redteam_report
            if rt.user_feedback:
                st.info(f"📝 **用户打回意见：**\n{rt.user_feedback}")
            for issue in rt.issues:
                st.markdown(f"- **[{issue.aspect}]** {issue.description} → {issue.suggestion}")
            if rt.revision_plan:
                st.markdown(f"**总体修改方案：** {rt.revision_plan}")

    if _is_rewrite_result:
        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("♻️ 替换选中段落", key="replace_collab", type="primary"):
                if memory.replace_selection(collab_result.draft_text):
                    sync_editor_widget()
                    st.success("已用改写结果替换选中段落")
                    reset_results()
                    st.rerun()
                elif memory.count_selection() > 1:
                    st.warning("选中段落在文档中出现多次，无法唯一定位。请扩大选区后重试，或使用「追加到文档」。")
                else:
                    st.warning("未能在文档中定位选中段落，请使用「追加到文档」或手动替换。")
        with col2:
            if st.button("➕ 追加到文档", key="append_collab"):
                memory.append_text(collab_result.draft_text)
                sync_editor_widget()
                # 追加完成后自动退出结果面板
                st.session_state.collaborative_result = None
                st.success("已追加到文档末尾")
                st.rerun()
        with col3:
            st.download_button(
                "下载协作成文",
                data=collab_result.draft_text,
                file_name="collaborative_rewrite.md",
                mime="text/markdown",
            )
    else:
        col1, col2 = st.columns(2)
        with col1:
            if st.button("➕ 追加到文档", key="append_collab"):
                memory.append_text(collab_result.draft_text)
                sync_editor_widget()
                # 追加完成后自动退出结果面板
                st.session_state.collaborative_result = None
                st.success("已追加到文档末尾")
                st.rerun()
        with col2:
            st.download_button(
                "下载协作成文",
                data=collab_result.draft_text,
                file_name="collaborative_writing.md",
                mime="text/markdown",
            )

    if collab_result.is_valid:
        st.success("✅ 未发现明显设定矛盾")
    else:
        st.error(f"⚠️ 发现 {len(collab_result.violations)} 处潜在问题")
        render_violations(collab_result.violations)


# -------------------- 03 // 任务日志 --------------------
if memory.history:
    deck_header(st, "04", "任务日志", "MISSION LOG")
    for item in reversed(memory.history[-10:]):
        with st.container(border=True):
            st.markdown(f"**{item['action']}** · {item['timestamp'][:16]}")
            st.caption(f"输入：{item['input_summary']}")
            st.caption(f"输出：{item['output_summary']}")


# -------------------- 作品repo 自动保存 --------------------
autosave_if_dirty()
