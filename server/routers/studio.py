"""写作工坊（Studio）REST API 路由（前缀 /api/studio）。

完整写作引擎能力（普通 JSON/表单请求）：
- 作品管理（WorkStore）：列表 / 新建 / 激活 / 重命名 / 删除
- 主文本与设定文本：GET / PUT document_text 与 setting_text
- .docx 上传 / 下载（DocxIO）
- 快照管理：列表 / 创建 / 恢复 / 删除
- 世界 wiki：生成 / 按主文本更新 / 天意干预（按设定文本更新）/ 对话维护 / 体检 / 批量修复 / Markdown 可逆编辑 / 页面 CRUD
- 上下文注入：理解对齐（UnderstandingAgent）、同人模式（ReferenceWork）、二重身风格（WritingStyleSkill / SkillStore）
- 写作工具：设定评价、续写、优化、文生图提示词、集群审议（均自动注入 reference/style/understanding）
- 三智能体协作流水线：Research → 可选世界推演（WorldSimulation）→ Plot → Language → Redteam 打回修改循环
- 共创续写（CoCreationSession）：多轮对话式共创、轮次编辑记录与一键同步至正文
"""

import io  # noqa: F401 - 保留便于后续扩展
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, TypeVar
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server import deps
from writing_assistant.adversary import (
    AdversaryClock,
    CoupledMapAdversaryEngine,
    seed_adversary_clocks,
)
from writing_assistant.agents import (
    ContinuationAgent,
    ImagePromptAgent,
    SettingFeedbackAgent,
    UnderstandingAgent,
    WritingOptimizer,
)
from writing_assistant.cocreation_agent import CoCreationSession
from writing_assistant.collaborative_agents import CollaborativeWritingPipeline
from writing_assistant.council_agents import EditorCouncilAgent
from writing_assistant.docx_io import DocxIO
from writing_assistant.llm_client import LLMError
from writing_assistant.memory import DocumentMemory
from writing_assistant.models import (
    PlotOutline,
    RedteamReport,
    ReferenceWork,
    ResearchBrief,
    WritingStyleSkill,
)
from writing_assistant.reference_agent import ReferenceAgent
from writing_assistant.simulation_agent import WorldSimulationAgent
from writing_assistant.style_distiller import DistillationAgent, SkillStore
from writing_assistant.pacer import (
    MonteiroBifurcationPacer,
    build_prose_pacer_context,
    is_global_pacer_enabled,
)
from writing_assistant.trajectory import (
    DeterministicTakensObserver,
    build_prose_trajectory_context,
    split_narrative_segments,
)
from writing_assistant.work_store import WorkStore
from writing_assistant.world_wiki import WIKI_CATEGORIES, WikiPage, WorldWiki
from writing_assistant.world_wiki_agent import LintIssue, WorldWikiAgent

router = APIRouter(prefix="/api/studio", tags=["studio"])

T = TypeVar("T")


# -------------------- 依赖与工具函数 --------------------


def get_data_dir() -> Path:
    """获取数据根目录（复用 server.deps.get_data_dir）。"""
    return deps.get_data_dir()


def get_client() -> Any:
    """获取 LLM 客户端（复用 server.deps.get_client）。"""
    return deps.get_client()


def get_work_store() -> WorkStore:
    """基于当前数据根目录构造 WorkStore（复用 server.deps.get_work_store）。"""
    return deps.get_work_store()


def get_skill_store() -> SkillStore:
    """基于当前数据根目录构造二重身风格库 SkillStore。"""
    return SkillStore(base_dir=deps.get_styles_dir())


def _resolve_injection_context(
    memory: DocumentMemory,
    understanding_override: str = "",
    style_author_override: Optional[str] = None,
    use_reference: bool = True,
    use_style: bool = True,
) -> tuple[str, str, str]:
    """统一解析 (understanding, reference_ctx, style_ctx) 上下文注入段。"""
    understanding = (understanding_override or "").strip() or (memory.understanding or "").strip()
    reference_ctx = (
        ReferenceAgent.to_context(memory.reference_work)
        if use_reference and memory.reference_work is not None
        else ""
    )
    style_ctx = ""
    if use_style:
        author = (
            style_author_override.strip()
            if style_author_override is not None
            else str(memory.metadata.get("active_style", "")).strip()
        )
        if author:
            skill = get_skill_store().load(author)
            if skill is not None:
                style_ctx = DistillationAgent.to_context(skill)
    return understanding, reference_ctx, style_ctx


def _load_cocreation(memory: DocumentMemory) -> CoCreationSession:
    """从 memory.metadata 恢复共创会话，不存在则以当前正文初始化。"""
    raw = memory.metadata.get("cocreation")
    if isinstance(raw, dict) and "turns" in raw:
        try:
            return CoCreationSession.from_dict(raw)
        except Exception:
            pass
    return CoCreationSession(base_context=memory.document_text)


def _save_cocreation(memory: DocumentMemory, session: CoCreationSession) -> None:
    """将共创会话写回 memory.metadata。"""
    memory.metadata["cocreation"] = session.to_dict()


def _serialize_cocreation(session: CoCreationSession) -> Dict[str, Any]:
    return {
        "base_context": session.base_context,
        "turns": [
            {
                **t.model_dump(),
                "final_text": t.final_text,
                "is_edited": t.is_edited,
            }
            for t in session.turns
        ],
        "story_text": session.story_text(),
        "turn_count": len(session.turns),
    }


def _require_llm_client() -> Any:
    """取得可用 LLM 客户端，未配置时转为 503。"""
    client = deps.require_client()
    if client is None:
        raise HTTPException(status_code=503, detail="LLM 未配置，请先设置 API Key。")
    return client


def _call_llm(fn: Callable[[], T]) -> T:
    """统一封装 LLM 调用异常为合适的 HTTP 错误码。"""
    try:
        return fn()
    except HTTPException:
        raise
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=f"LLM 调用失败：{exc}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=f"LLM 输出解析失败：{exc}") from exc


def _find_work_entry(store: WorkStore, work_id: str) -> Dict[str, Any]:
    """查找作品注册表条目，不存在时抛出 404。"""
    for item in store.list_works():
        if item.get("id") == work_id:
            return item
    raise HTTPException(status_code=404, detail=f"作品不存在：{work_id}")


def _load_work(store: WorkStore, work_id: str) -> tuple[Dict[str, Any], DocumentMemory]:
    """校验并加载作品及其 DocumentMemory。"""
    entry = _find_work_entry(store, work_id)
    _doc_text, memory = store.load_work(work_id)
    return entry, memory


def _validate_snapshot_name(name: str) -> str:
    """防止快照文件名路径穿越。"""
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".txt"):
        raise HTTPException(status_code=400, detail=f"非法的快照文件名：{name}")
    return name


def _wiki_freshness(memory: DocumentMemory) -> tuple[bool, bool, str]:
    """返回 (主文本是否落后, 设定文本是否变化, 主文本变更模式)。"""
    wiki = memory.world_wiki
    if wiki is None:
        return False, False, "none"
    new_text, mode = wiki.extract_new_text(memory.document_text)
    doc_stale = mode != "none" and bool(new_text)
    setting_stale = wiki.setting_changed(memory.setting_text)
    return doc_stale, setting_stale, mode


def _serialize_document(entry: Dict[str, Any], memory: DocumentMemory) -> Dict[str, Any]:
    """构造作品文档与设定响应体。"""
    doc_stale, setting_stale, doc_mode = _wiki_freshness(memory)
    return {
        "work_id": entry["id"],
        "title": entry.get("title", memory.metadata.get("title", "未命名作品")),
        "document_text": memory.document_text,
        "setting_text": memory.setting_text,
        "word_count": memory.word_count(),
        "paragraph_count": memory.paragraph_count(),
        "updated_at": memory.metadata.get("updated_at") or entry.get("updated_at", ""),
        "wiki_version": memory.world_wiki.version if memory.world_wiki is not None else 0,
        "has_wiki": memory.world_wiki is not None,
        "doc_stale": doc_stale,
        "doc_change_mode": doc_mode,
        "setting_stale": setting_stale,
        "understanding": memory.understanding or "",
        "has_reference": memory.reference_work is not None,
        "reference_title": memory.reference_work.title if memory.reference_work is not None else "",
        "active_style": str(memory.metadata.get("active_style", "") or ""),
        "trajectory_enabled": bool(memory.trajectory_enabled),
        "pacer_enabled": bool(memory.pacer_enabled and is_global_pacer_enabled()),
        "local_pacer_enabled": bool(memory.pacer_enabled),
        "pacer_manual_s": memory.pacer_manual_s,
    }


def _serialize_page(page: WikiPage) -> Dict[str, Any]:
    """序列化单个 WikiPage，补齐规范 page_id。"""
    data = page.model_dump()
    data["page_id"] = page.normalized_id()
    return data


def _serialize_wiki(memory: DocumentMemory) -> Dict[str, Any]:
    """序列化作品的世界 wiki 完整视图。"""
    wiki = memory.world_wiki
    doc_stale, setting_stale, doc_mode = _wiki_freshness(memory)
    if wiki is None:
        return {
            "exists": False,
            "title": memory.metadata.get("title", "未命名世界"),
            "version": 0,
            "pages": [],
            "log": [],
            "stats": {"pages": 0, "rules": 0, "characters": 0, "locations": 0, "version": 0},
            "categories": list(WIKI_CATEGORIES),
            "index_markdown": "",
            "markdown": "",
            "doc_stale": False,
            "doc_change_mode": "none",
            "setting_stale": False,
        }
    return {
        "exists": True,
        "title": wiki.title,
        "version": wiki.version,
        "pages": [_serialize_page(p) for p in wiki.pages],
        "log": list(wiki.log),
        "stats": wiki.stats(),
        "categories": list(WIKI_CATEGORIES),
        "index_markdown": wiki.index_markdown(),
        "markdown": wiki.to_markdown_editable(),
        "doc_stale": doc_stale,
        "doc_change_mode": doc_mode,
        "setting_stale": setting_stale,
        "understanding": memory.understanding or "",
        "has_reference": memory.reference_work is not None,
        "reference_title": memory.reference_work.title if memory.reference_work is not None else "",
        "active_style": str(memory.metadata.get("active_style", "") or ""),
        "trajectory_enabled": bool(memory.trajectory_enabled),
        "pacer_enabled": bool(memory.pacer_enabled and is_global_pacer_enabled()),
        "local_pacer_enabled": bool(memory.pacer_enabled),
        "pacer_manual_s": memory.pacer_manual_s,
    }


def _serialize_snapshots(store: WorkStore, work_id: str) -> List[Dict[str, Any]]:
    """构造带元信息的快照列表（新 → 旧）。"""
    snap_dir = store.work_dir(work_id) / "snapshots"
    items: List[Dict[str, Any]] = []
    for name in store.list_snapshots(work_id):
        path = snap_dir / name
        stat = path.stat() if path.exists() else None
        created_at = (
            datetime.fromtimestamp(stat.st_mtime).isoformat() if stat is not None else ""
        )
        size = stat.st_size if stat is not None else 0
        items.append(
            {
                "name": name,
                "size": size,
                "created_at": created_at,
                "is_auto": name.endswith(f"_{store.AUTO_REASON}.txt"),
            }
        )
    return items


# -------------------- 请求模型 --------------------


class CreateWorkRequest(BaseModel):
    """新建作品请求。"""

    title: str = Field(..., min_length=1, max_length=120)


class RenameWorkRequest(BaseModel):
    """重命名作品请求。"""

    title: str = Field(..., min_length=1, max_length=120)


class UpdateDocumentRequest(BaseModel):
    """更新主文本 / 设定文本请求。"""

    document_text: Optional[str] = None
    setting_text: Optional[str] = None
    title: Optional[str] = None


class UpdateSettingRequest(BaseModel):
    """更新设定文本请求。"""

    setting_text: str


class CreateSnapshotRequest(BaseModel):
    """创建快照请求。"""

    reason: str = Field(default="manual", max_length=40)


class WikiGenerateRequest(BaseModel):
    """生成初始世界 wiki 请求。"""

    source_text: Optional[str] = None
    understanding: str = ""


class WikiUpdateFromDocRequest(BaseModel):
    """按主文本增量更新世界 wiki 请求。"""

    force_text: Optional[str] = None


class WikiInterveneRequest(BaseModel):
    """天意干预（按设定文本增量重构 wiki）请求。"""

    setting_text: Optional[str] = None


class WikiRefineRequest(BaseModel):
    """按自然语言指令维护世界 wiki 请求。"""

    instruction: str = Field(..., min_length=1)


class WikiFixRequest(BaseModel):
    """批量修复体检问题请求。"""

    issues: List[LintIssue] = Field(default_factory=list)


class WikiLintRequest(BaseModel):
    """体检请求。"""

    full: bool = False


class WikiMarkdownUpdateRequest(BaseModel):
    """整本 Markdown 可逆编辑保存请求。"""

    markdown: str
    title: Optional[str] = None


class WikiPageCreateRequest(BaseModel):
    """新建 wiki 页面请求。"""

    title: str = Field(..., min_length=1)
    category: str = "概念"
    infobox: Dict[str, Any] = Field(default_factory=dict)
    content: str = ""
    links: List[str] = Field(default_factory=list)


class WikiPageUpdateRequest(BaseModel):
    """更新 wiki 页面请求。"""

    title: Optional[str] = None
    category: Optional[str] = None
    infobox: Optional[Dict[str, Any]] = None
    content: Optional[str] = None
    links: Optional[List[str]] = None


class FeedbackToolRequest(BaseModel):
    """设定评价工具请求。"""

    setting_text: Optional[str] = None
    understanding: str = ""


class ContinueToolRequest(BaseModel):
    """续写工具请求。"""

    context: Optional[str] = None
    understanding: str = ""
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    max_iterations: int = Field(default=3, ge=1, le=5)
    append: bool = False


class OptimizeToolRequest(BaseModel):
    """优化工具请求。"""

    selected_text: str = Field(..., min_length=1)
    use_document_context: bool = True
    understanding: str = ""
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    max_iterations: int = Field(default=3, ge=1, le=5)
    replace: bool = False


class ImagePromptsToolRequest(BaseModel):
    """文生图提示词工具请求。"""

    text: Optional[str] = None
    image_type: Literal["概念图", "角色", "场景", "氛围板"] = "场景"
    target_model: Literal["midjourney", "gpt-image"] = "midjourney"
    count: int = Field(default=3, ge=1, le=6)
    understanding: str = ""


class CouncilToolRequest(BaseModel):
    """集群审议工具请求。"""

    text: Optional[str] = None
    understanding: str = ""


# -------------------- 作品管理 --------------------


@router.get("/works")
def list_works() -> Dict[str, Any]:
    """列出全部作品及当前激活作品 id。"""
    store = get_work_store()
    return {"works": store.list_works(), "active_id": store.active_id()}


@router.post("/works")
def create_work(body: CreateWorkRequest) -> Dict[str, Any]:
    """新建作品并设为激活。"""
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="作品标题不能为空。")
    store = get_work_store()
    work_id = store.create_work(title)
    if not is_global_pacer_enabled():
        _, mem = store.load_work(work_id)
        mem.pacer_enabled = False
        store.save_work(work_id, mem)
    entry = _find_work_entry(store, work_id)
    return {"work": entry, "id": work_id, "title": title, "active_id": store.active_id()}


@router.post("/works/{work_id}/activate")
def activate_work(work_id: str) -> Dict[str, Any]:
    """切换当前激活作品。"""
    store = get_work_store()
    _find_work_entry(store, work_id)
    store.set_active(work_id)
    return {"ok": True, "active_id": work_id}


@router.patch("/works/{work_id}")
def rename_work(work_id: str, body: RenameWorkRequest) -> Dict[str, Any]:
    """重命名作品。"""
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="作品标题不能为空。")
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    store.rename_work(work_id, title)
    memory.metadata["title"] = title
    store.save_work(work_id, memory)
    return {"ok": True, "id": work_id, "title": title}


@router.delete("/works/{work_id}")
def delete_work(work_id: str) -> Dict[str, Any]:
    """删除作品。"""
    store = get_work_store()
    _find_work_entry(store, work_id)
    store.delete_work(work_id)
    return {"ok": True, "active_id": store.active_id()}


# -------------------- 主文本与设定文本 --------------------


@router.get("/works/{work_id}/document")
def get_document(work_id: str) -> Dict[str, Any]:
    """读取作品主文本、设定文本与统计/新鲜度信息。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    return _serialize_document(entry, memory)


@router.put("/works/{work_id}/document")
def update_document(work_id: str, body: UpdateDocumentRequest) -> Dict[str, Any]:
    """更新作品主文本和/或设定文本。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    if body.document_text is not None and body.document_text != memory.document_text:
        memory.update_document(body.document_text)
    if body.setting_text is not None and body.setting_text != memory.setting_text:
        memory.update_setting_text(body.setting_text)
    if body.title is not None and body.title.strip():
        new_title = body.title.strip()
        store.rename_work(work_id, new_title)
        memory.metadata["title"] = new_title
        entry = {**entry, "title": new_title}
    store.save_work(work_id, memory)
    return _serialize_document(entry, memory)


@router.get("/works/{work_id}/setting")
def get_setting(work_id: str) -> Dict[str, Any]:
    """单独读取作品设定文本。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    _doc_stale, setting_stale, _mode = _wiki_freshness(memory)
    return {
        "work_id": entry["id"],
        "setting_text": memory.setting_text,
        "setting_stale": setting_stale,
    }


@router.put("/works/{work_id}/setting")
def update_setting(work_id: str, body: UpdateSettingRequest) -> Dict[str, Any]:
    """单独更新作品设定文本。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    memory.update_setting_text(body.setting_text)
    store.save_work(work_id, memory)
    _doc_stale, setting_stale, _mode = _wiki_freshness(memory)
    return {
        "work_id": entry["id"],
        "setting_text": memory.setting_text,
        "setting_stale": setting_stale,
    }


# -------------------- .docx 上传 / 下载 --------------------


@router.post("/works/{work_id}/docx/upload")
async def upload_docx(
    work_id: str,
    file: UploadFile = File(...),
    target: Literal["document", "setting"] = Query(default="document"),
) -> Dict[str, Any]:
    """上传 .docx 并写入作品主文本或设定文本。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空。")
    filename = file.filename or "uploaded.docx"
    try:
        text = DocxIO.read_docx(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f".docx 解析失败：{exc}") from exc

    if target == "setting":
        memory.update_setting_text(text)
    else:
        memory.update_document(text, filename=filename)
        if memory.metadata.get("title"):
            store.rename_work(work_id, memory.metadata["title"])
    memory.record(f"docx_upload_{target}", input_summary=filename, output_summary=f"{len(text)} 字")
    store.save_work(work_id, memory)
    entry = _find_work_entry(store, work_id)
    return {
        "ok": True,
        "target": target,
        "filename": filename,
        "text": text,
        "document": _serialize_document(entry, memory),
    }


@router.get("/works/{work_id}/docx/download")
def download_docx(
    work_id: str,
    target: Literal["document", "setting"] = Query(default="document"),
) -> Response:
    """将作品主文本或设定文本导出为 .docx 文件下载。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    text = memory.setting_text if target == "setting" else memory.document_text
    data = DocxIO.to_bytes(text)
    title = entry.get("title") or work_id
    suffix = "_设定" if target == "setting" else ""
    utf8_name = quote(f"{title}{suffix}.docx")
    ascii_fallback = "setting.docx" if target == "setting" else "document.docx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_name}'
            )
        },
    )


# -------------------- 快照管理 --------------------


@router.get("/works/{work_id}/snapshots")
def list_snapshots(work_id: str) -> Dict[str, Any]:
    """列出作品全部文档快照（新 → 旧）。"""
    store = get_work_store()
    _find_work_entry(store, work_id)
    return {"snapshots": _serialize_snapshots(store, work_id)}


@router.post("/works/{work_id}/snapshots")
def create_snapshot(work_id: str, body: CreateSnapshotRequest) -> Dict[str, Any]:
    """为作品创建文档快照。"""
    store = get_work_store()
    _find_work_entry(store, work_id)
    reason = body.reason.strip() or "manual"
    name = store.snapshot(work_id, reason=reason)
    return {"name": name, "snapshots": _serialize_snapshots(store, work_id)}


@router.post("/works/{work_id}/snapshots/{name}/restore")
def restore_snapshot(work_id: str, name: str) -> Dict[str, Any]:
    """将指定快照恢复为作品当前主文本。"""
    safe_name = _validate_snapshot_name(name)
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    text = store.restore_snapshot(work_id, safe_name)
    if text is None:
        raise HTTPException(status_code=404, detail=f"快照不存在：{safe_name}")
    memory.update_document(text)
    memory.record("snapshot_restore", input_summary=safe_name, output_summary=f"{len(text)} 字")
    store.save_work(work_id, memory)
    return {
        "ok": True,
        "name": safe_name,
        "document": _serialize_document(entry, memory),
    }


@router.delete("/works/{work_id}/snapshots/{name}")
def delete_snapshot(work_id: str, name: str) -> Dict[str, Any]:
    """删除指定快照。"""
    safe_name = _validate_snapshot_name(name)
    store = get_work_store()
    _find_work_entry(store, work_id)
    ok = store.delete_snapshot(work_id, safe_name)
    if not ok:
        raise HTTPException(status_code=404, detail=f"快照不存在：{safe_name}")
    return {"ok": True, "name": safe_name}


# -------------------- 世界 wiki --------------------


@router.get("/works/{work_id}/wiki")
def get_wiki(work_id: str) -> Dict[str, Any]:
    """获取作品的世界 wiki 完整视图。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    return _serialize_wiki(memory)


@router.get("/works/{work_id}/wiki/markdown")
def get_wiki_markdown(work_id: str) -> Dict[str, Any]:
    """获取可逆编辑的世界 wiki Markdown。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    wiki = memory.world_wiki
    if wiki is None:
        raise HTTPException(status_code=404, detail="当前作品尚未创建世界 wiki。")
    return {
        "title": wiki.title,
        "version": wiki.version,
        "markdown": wiki.to_markdown_editable(),
    }


@router.put("/works/{work_id}/wiki/markdown")
def save_wiki_markdown(work_id: str, body: WikiMarkdownUpdateRequest) -> Dict[str, Any]:
    """保存整本可逆编辑的世界 wiki Markdown。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    old_wiki = memory.world_wiki
    title = (body.title or "").strip() or (old_wiki.title if old_wiki else memory.metadata.get("title", "未命名世界"))
    try:
        new_wiki = WorldWiki.from_markdown_editable(body.markdown, title=title)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Markdown 解析失败：{exc}") from exc

    if old_wiki is not None:
        new_wiki.version = old_wiki.version + 1
        new_wiki.log = list(old_wiki.log)
        new_wiki.source_doc_len = old_wiki.source_doc_len
        new_wiki.source_doc_md5 = old_wiki.source_doc_md5
        new_wiki.source_setting_len = old_wiki.source_setting_len
        new_wiki.source_setting_md5 = old_wiki.source_setting_md5
    new_wiki.log_entry(f"manual-md | 人工保存整本 Markdown，共 {len(new_wiki.pages)} 页")
    memory.world_wiki = new_wiki
    store.save_work(work_id, memory)
    return _serialize_wiki(memory)


@router.post("/works/{work_id}/wiki/generate")
def generate_wiki(work_id: str, body: WikiGenerateRequest) -> Dict[str, Any]:
    """从设定文本（或主文本兜底）生成初始世界 wiki。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    source = (body.source_text or "").strip() or memory.setting_text.strip() or memory.document_text.strip()
    if not source:
        raise HTTPException(status_code=400, detail="没有可用于生成世界 wiki 的文本，请先填写设定文本或主文本。")
    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    wiki = _call_llm(lambda: agent.generate(source, understanding=body.understanding))
    if body.source_text and body.source_text.strip() and not memory.setting_text.strip():
        memory.update_setting_text(body.source_text)
    memory.world_wiki = wiki
    memory.record("wiki_generate", output_summary=f"生成 {len(wiki.pages)} 页")
    store.save_work(work_id, memory)
    return {"wiki": _serialize_wiki(memory), "changed_count": len(wiki.pages)}


@router.post("/works/{work_id}/wiki/update-from-doc")
def update_wiki_from_doc(work_id: str, body: WikiUpdateFromDocRequest) -> Dict[str, Any]:
    """按主文本增量更新世界 wiki。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=400, detail="请先生成世界 wiki。")

    wiki = memory.world_wiki
    if body.force_text is not None and body.force_text.strip():
        new_text = body.force_text.strip()
        mode = "manual"
    else:
        new_text, mode = wiki.extract_new_text(memory.document_text)
        if mode == "none" or not new_text:
            return {
                "wiki": _serialize_wiki(memory),
                "changed": [],
                "deleted": [],
                "mode": "none",
                "message": "主文本相对于上次同步无新增内容。",
            }

    note = "文档中部有改动，文本取自末尾窗口" if mode == "modified" else ""
    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    wiki, changed, deleted = _call_llm(lambda: agent.update_from_text(wiki, new_text, note=note))
    if mode != "manual":
        wiki.mark_source(memory.document_text)
    memory.world_wiki = wiki
    memory.record("wiki_update_doc", output_summary=f"更新 {len(changed)} 页，删除 {len(deleted)} 页")
    store.save_work(work_id, memory)
    return {
        "wiki": _serialize_wiki(memory),
        "changed": changed,
        "deleted": deleted,
        "mode": mode,
        "message": f"已更新 {len(changed)} 页" + (f"，删除 {len(deleted)} 页" if deleted else ""),
    }


@router.post("/works/{work_id}/wiki/intervene")
def intervene_wiki(work_id: str, body: WikiInterveneRequest) -> Dict[str, Any]:
    """天意干预：以设定文本为 canon 增量重构世界 wiki。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    setting_text = body.setting_text if body.setting_text is not None else memory.setting_text
    if not setting_text.strip():
        raise HTTPException(status_code=400, detail="设定文本为空，无法执行天意干预。")

    # 执行天意干预时同步存回设定甲板文本
    if body.setting_text is not None:
        memory.update_setting_text(body.setting_text)

    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    wiki, changed = _call_llm(lambda: agent.intervene(memory.world_wiki, setting_text))
    memory.world_wiki = wiki
    memory.record("wiki_intervene", output_summary=f"变更 {len(changed)} 页")
    store.save_work(work_id, memory)
    return {
        "wiki": _serialize_wiki(memory),
        "changed": changed,
        "setting_text": memory.setting_text,
    }


@router.post("/works/{work_id}/wiki/refine")
def refine_wiki(work_id: str, body: WikiRefineRequest) -> Dict[str, Any]:
    """按自然语言指令维护世界 wiki。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=400, detail="请先生成世界 wiki。")
    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    wiki, changed = _call_llm(lambda: agent.refine(memory.world_wiki, body.instruction.strip()))
    memory.world_wiki = wiki
    memory.record("wiki_refine", input_summary=body.instruction[:40], output_summary=f"变更 {len(changed)} 页")
    store.save_work(work_id, memory)
    return {"wiki": _serialize_wiki(memory), "changed": changed}


@router.post("/works/{work_id}/wiki/lint")
def lint_wiki(work_id: str, body: WikiLintRequest) -> Dict[str, Any]:
    """对世界 wiki 执行健康检查。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=400, detail="请先生成世界 wiki。")
    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    report = _call_llm(
        lambda: agent.lint_full(memory.world_wiki) if body.full else agent.lint(memory.world_wiki)
    )
    return report.model_dump()


@router.post("/works/{work_id}/wiki/fix")
def fix_wiki_issues(work_id: str, body: WikiFixRequest) -> Dict[str, Any]:
    """批量修复体检报告中的问题。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=400, detail="请先生成世界 wiki。")
    if not body.issues:
        return {"wiki": _serialize_wiki(memory), "changed": [], "deleted": []}
    client = _require_llm_client()
    agent = WorldWikiAgent(client)
    wiki, changed, deleted = _call_llm(lambda: agent.fix_lint_issues(memory.world_wiki, body.issues))
    memory.world_wiki = wiki
    memory.record("wiki_fix", output_summary=f"修复后更新 {len(changed)} 页，删除 {len(deleted)} 页")
    store.save_work(work_id, memory)
    return {"wiki": _serialize_wiki(memory), "changed": changed, "deleted": deleted}


@router.post("/works/{work_id}/wiki/pages")
def create_wiki_page(work_id: str, body: WikiPageCreateRequest) -> Dict[str, Any]:
    """新建或覆盖 wiki 页面（如作品无 wiki 则自动创建）。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        memory.world_wiki = WorldWiki(title=entry.get("title", "未命名世界"))
    category = body.category if body.category in WIKI_CATEGORIES else "概念"
    page = WikiPage(
        title=body.title.strip(),
        category=category,
        infobox=body.infobox,
        content=body.content,
        links=body.links,
    )
    memory.world_wiki.upsert_page(page)
    memory.world_wiki.log_entry(f"manual | 新增页面「{page.title}」")
    store.save_work(work_id, memory)
    return {"page": _serialize_page(page), "wiki_version": memory.world_wiki.version}


@router.get("/works/{work_id}/wiki/pages/{page_id}")
def get_wiki_page(work_id: str, page_id: str) -> Dict[str, Any]:
    """读取单个 wiki 页面。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=404, detail="当前作品尚未创建世界 wiki。")
    page = memory.world_wiki.get_page(page_id)
    if page is None:
        raise HTTPException(status_code=404, detail=f"页面不存在：{page_id}")
    return _serialize_page(page)


@router.put("/works/{work_id}/wiki/pages/{page_id}")
def update_wiki_page(work_id: str, page_id: str, body: WikiPageUpdateRequest) -> Dict[str, Any]:
    """更新指定 wiki 页面。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=404, detail="当前作品尚未创建世界 wiki。")
    existing = memory.world_wiki.get_page(page_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"页面不存在：{page_id}")

    category = body.category if body.category is not None else existing.category
    if category not in WIKI_CATEGORIES:
        category = "概念"
    updated = WikiPage(
        page_id=existing.normalized_id(),
        title=(body.title.strip() if body.title is not None and body.title.strip() else existing.title),
        category=category,
        infobox=body.infobox if body.infobox is not None else existing.infobox,
        content=body.content if body.content is not None else existing.content,
        links=body.links if body.links is not None else existing.links,
    )
    memory.world_wiki.upsert_page(updated)
    memory.world_wiki.log_entry(f"manual | 编辑页面「{updated.title}」")
    store.save_work(work_id, memory)
    return {"page": _serialize_page(updated), "wiki_version": memory.world_wiki.version}


@router.delete("/works/{work_id}/wiki/pages/{page_id}")
def delete_wiki_page(work_id: str, page_id: str) -> Dict[str, Any]:
    """删除指定 wiki 页面。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if memory.world_wiki is None:
        raise HTTPException(status_code=404, detail="当前作品尚未创建世界 wiki。")
    page = memory.world_wiki.get_page(page_id)
    if page is None or not memory.world_wiki.remove_page(page_id):
        raise HTTPException(status_code=404, detail=f"页面不存在：{page_id}")
    memory.world_wiki.log_entry(f"manual | 删除页面「{page.title}」")
    store.save_work(work_id, memory)
    return {"ok": True, "page_id": page_id, "wiki_version": memory.world_wiki.version}


# -------------------- 写作工具 --------------------


@router.post("/works/{work_id}/tools/feedback")
def tool_setting_feedback(work_id: str, body: FeedbackToolRequest) -> Dict[str, Any]:
    """设定评价：对设定文本给出坦率专业反馈。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    text = (body.setting_text if body.setting_text is not None else memory.setting_text).strip()
    if not text:
        raise HTTPException(status_code=400, detail="设定文本为空，请先输入或保存设定文本。")
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory, body.understanding)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    client = _require_llm_client()
    agent = SettingFeedbackAgent(client)
    feedback = _call_llm(
        lambda: agent.run(text, understanding=understanding, reference=reference_ctx, style=style_ctx)
    )
    memory.record("setting_feedback", input_summary=f"{len(text)} 字", output_summary=f"{len(feedback)} 字")
    store.save_work(work_id, memory)
    return {"feedback": feedback}


@router.post("/works/{work_id}/tools/continue")
def tool_continue(work_id: str, body: ContinueToolRequest) -> Dict[str, Any]:
    """自动续写：带符号逻辑校验与 Reflection 修正。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    context = (
        body.context.strip()
        if body.context is not None and body.context.strip()
        else memory.get_context_for_continuation().strip()
    )
    if not context:
        raise HTTPException(status_code=400, detail="主文本为空，无法续写。")
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory, body.understanding)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    traj_ctx = build_prose_trajectory_context(
        context,
        enabled=memory.trajectory_enabled,
        override_hint=understanding,
    )
    if traj_ctx:
        reference_ctx = f"{reference_ctx}\n\n{traj_ctx}".strip() if reference_ctx else traj_ctx
    pacer_ctx = build_prose_pacer_context(
        context,
        enabled=memory.pacer_enabled,
        active_clocks=(memory.adversary_clocks if memory.adversary_enabled else None),
        manual_s=memory.pacer_manual_s,
        override_hint=understanding,
    )
    if pacer_ctx:
        reference_ctx = f"{reference_ctx}\n\n{pacer_ctx}".strip() if reference_ctx else pacer_ctx
    client = _require_llm_client()
    agent = ContinuationAgent(
        client,
        max_iterations=body.max_iterations,
        world_wiki=memory.world_wiki,
    )
    result = _call_llm(
        lambda: agent.run(
            context=context,
            understanding=understanding,
            reference=reference_ctx,
            style=style_ctx,
            temperature=body.temperature,
        )
    )
    appended = False
    if body.append and result.text.strip():
        memory.append_text(result.text.strip())
        appended = True
    memory.record("continue", input_summary=f"{len(context)} 字", output_summary=f"{len(result.text)} 字")
    store.save_work(work_id, memory)
    payload = result.model_dump()
    payload["appended"] = appended
    if appended:
        payload["document_text"] = memory.document_text
    return payload


@router.post("/works/{work_id}/tools/optimize")
def tool_optimize(work_id: str, body: OptimizeToolRequest) -> Dict[str, Any]:
    """写作优化：润色选中段落，可选直接替换原文。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    selected = body.selected_text.strip()
    if not selected:
        raise HTTPException(status_code=400, detail="请选择或输入需要优化的段落。")
    doc_context = memory.document_text if body.use_document_context else ""
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory, body.understanding)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    client = _require_llm_client()
    optimizer = WritingOptimizer(
        client,
        max_iterations=body.max_iterations,
        world_wiki=memory.world_wiki,
    )
    result = _call_llm(
        lambda: optimizer.run(
            selected_text=selected,
            document_context=doc_context,
            understanding=understanding,
            reference=reference_ctx,
            style=style_ctx,
            temperature=body.temperature,
        )
    )
    replaced = False
    match_count = memory.document_text.count(body.selected_text)
    if body.replace:
        memory.update_selected(body.selected_text)
        replaced = memory.replace_selection(result.text)
    memory.record("optimize", input_summary=f"{len(selected)} 字", output_summary=f"{len(result.text)} 字")
    store.save_work(work_id, memory)
    payload = result.model_dump()
    payload["replaced"] = replaced
    payload["match_count"] = match_count
    if replaced:
        payload["document_text"] = memory.document_text
    return payload


@router.post("/works/{work_id}/tools/image-prompts")
def tool_image_prompts(work_id: str, body: ImagePromptsToolRequest) -> Dict[str, Any]:
    """文生图提示词：为选中段落或设定生成 Midjourney / GPT-Image 提示词。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    text = (
        (body.text or "").strip()
        or memory.selected_text.strip()
        or memory.setting_text.strip()
        or memory.document_text[:1500].strip()
    )
    if not text:
        raise HTTPException(status_code=400, detail="没有可用于生成图片提示词的文本。")
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory, body.understanding)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    client = _require_llm_client()
    agent = ImagePromptAgent(client)
    prompts = _call_llm(
        lambda: agent.run(
            setting_text=text,
            image_type=body.image_type,
            target_model=body.target_model,
            count=body.count,
            understanding=understanding,
            reference=reference_ctx,
            style=style_ctx,
        )
    )
    memory.record("image_prompts", input_summary=f"{body.image_type}/{body.target_model}", output_summary=f"{len(prompts)} 条")
    store.save_work(work_id, memory)
    return {"prompts": [p.model_dump() for p in prompts]}


@router.post("/works/{work_id}/tools/council")
def tool_council(work_id: str, body: CouncilToolRequest) -> Dict[str, Any]:
    """集群审议：多位编辑并行审阅 + 主编聚合输出综合评价报告。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    text = (body.text if body.text is not None and body.text.strip() else memory.document_text).strip()
    if not text:
        raise HTTPException(status_code=400, detail="没有可供集群审议的文本。")
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory, body.understanding)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    client = _require_llm_client()
    agent = EditorCouncilAgent(client)
    report = _call_llm(
        lambda: agent.run(
            text=text,
            understanding=understanding,
            reference=reference_ctx,
            style=style_ctx,
        )
    )
    memory.record("editor_council", input_summary=f"{len(text)} 字", output_summary=f"评分 {report.overall_score}/10")
    store.save_work(work_id, memory)
    return report.model_dump()


# -------------------- 理解对齐 / 同人模式 / 二重身风格 --------------------


class UnderstandingGenerateRequest(BaseModel):
    source: Literal["document", "setting"] = "document"


class UnderstandingUpdateRequest(BaseModel):
    understanding: str = ""


class ReferenceRetrieveRequest(BaseModel):
    work_title: str = Field(..., min_length=1)
    hint: str = ""


class ReferenceExtractRequest(BaseModel):
    text: str = Field(..., min_length=1)


class ReferenceUpdateRequest(BaseModel):
    reference: ReferenceWork


class StyleDistillRequest(BaseModel):
    author: str = Field(..., min_length=1)
    source: Literal["document", "selected", "custom"] = "document"
    text: str = ""
    source_note: str = ""
    activate: bool = True


class ActiveStyleRequest(BaseModel):
    author: str = ""


@router.post("/works/{work_id}/understanding")
def generate_understanding(work_id: str, body: UnderstandingGenerateRequest) -> Dict[str, Any]:
    """生成对作品主文本或设定文本的理解概括并缓存。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    text = (memory.setting_text if body.source == "setting" else memory.document_text).strip()
    if not text:
        raise HTTPException(status_code=400, detail="目标文本为空，请先输入内容。")
    client = _require_llm_client()
    summary = _call_llm(lambda: UnderstandingAgent(client).run(text))
    memory.understanding = summary
    store.save_work(work_id, memory)
    return {"understanding": memory.understanding}


@router.put("/works/{work_id}/understanding")
def update_understanding(work_id: str, body: UnderstandingUpdateRequest) -> Dict[str, Any]:
    """保存用户审阅/纠偏后的理解概括。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    memory.understanding = body.understanding.strip()
    store.save_work(work_id, memory)
    return {"understanding": memory.understanding}


@router.get("/works/{work_id}/reference")
def get_reference(work_id: str) -> Dict[str, Any]:
    """读取当前作品的同人参考作品设定。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    return {
        "reference": memory.reference_work.model_dump() if memory.reference_work else None,
        "context": ReferenceAgent.to_context(memory.reference_work),
    }


@router.post("/works/{work_id}/reference/retrieve")
def retrieve_reference(work_id: str, body: ReferenceRetrieveRequest) -> Dict[str, Any]:
    """联网检索并提炼同人参考作品设定。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    client = _require_llm_client()
    ref = _call_llm(lambda: ReferenceAgent(client).retrieve(body.work_title.strip(), hint=body.hint.strip()))
    memory.reference_work = ref
    store.save_work(work_id, memory)
    return {"reference": ref.model_dump(), "context": ReferenceAgent.to_context(ref)}


@router.post("/works/{work_id}/reference/extract")
def extract_reference(work_id: str, body: ReferenceExtractRequest) -> Dict[str, Any]:
    """从粘贴文本提炼同人参考作品设定。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    client = _require_llm_client()
    ref = _call_llm(lambda: ReferenceAgent(client).extract(body.text.strip()))
    memory.reference_work = ref
    store.save_work(work_id, memory)
    return {"reference": ref.model_dump(), "context": ReferenceAgent.to_context(ref)}


@router.put("/works/{work_id}/reference")
def save_reference(work_id: str, body: ReferenceUpdateRequest) -> Dict[str, Any]:
    """手动保存同人参考作品设定。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    memory.reference_work = body.reference
    store.save_work(work_id, memory)
    return {"reference": body.reference.model_dump(), "context": ReferenceAgent.to_context(body.reference)}


@router.delete("/works/{work_id}/reference")
def delete_reference(work_id: str) -> Dict[str, Any]:
    """清空同人参考作品设定。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    memory.reference_work = None
    store.save_work(work_id, memory)
    return {"ok": True}


@router.get("/styles")
def list_styles() -> Dict[str, Any]:
    """列出全部已蒸馏的二重身写作风格 skill。"""
    skill_store = get_skill_store()
    authors = skill_store.list_authors()
    items = []
    for author in authors:
        skill = skill_store.load(author)
        if skill is not None:
            items.append(skill.model_dump())
    return {"authors": authors, "styles": items}


@router.get("/styles/{author}")
def get_style(author: str) -> Dict[str, Any]:
    """查看某位作者的写作风格 skill。"""
    skill = get_skill_store().load(author)
    if skill is None:
        raise HTTPException(status_code=404, detail=f"未找到风格 skill：{author}")
    return {"skill": skill.model_dump(), "context": DistillationAgent.to_context(skill)}


@router.post("/works/{work_id}/styles/distill")
def distill_style(work_id: str, body: StyleDistillRequest) -> Dict[str, Any]:
    """从当前作品或自定义文本蒸馏写作风格 skill 并持久化。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    if body.source == "custom":
        text = body.text.strip()
    elif body.source == "selected":
        text = (body.text.strip() or memory.selected_text.strip())
    else:
        text = memory.document_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="用于蒸馏风格的文本为空。")
    client = _require_llm_client()
    note = body.source_note.strip() or entry.get("title", "")
    skill = _call_llm(lambda: DistillationAgent(client).distill(text, author=body.author.strip(), source_note=note))
    get_skill_store().save(skill)
    if body.activate:
        memory.metadata["active_style"] = skill.author
        store.save_work(work_id, memory)
    return {
        "skill": skill.model_dump(),
        "active_style": str(memory.metadata.get("active_style", "")),
    }


@router.put("/works/{work_id}/style/active")
def set_active_style(work_id: str, body: ActiveStyleRequest) -> Dict[str, Any]:
    """为当前作品激活或关闭二重身风格（author 为空字符串即关闭）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    author = body.author.strip()
    if author and get_skill_store().load(author) is None:
        raise HTTPException(status_code=404, detail=f"未找到风格 skill：{author}")
    memory.metadata["active_style"] = author
    store.save_work(work_id, memory)
    return {"active_style": author}


@router.delete("/styles/{author}")
def delete_style(author: str) -> Dict[str, Any]:
    """删除持久化风格 skill。"""
    ok = get_skill_store().delete(author)
    if not ok:
        raise HTTPException(status_code=404, detail=f"未找到风格 skill：{author}")
    return {"ok": True}


# -------------------- 三智能体协作流水线与世界推演 --------------------


class AdversaryConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    clocks: Optional[List[AdversaryClock]] = None


class TrajectoryConfigRequest(BaseModel):
    enabled: bool = True


class PacerConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    manual_s: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    clear_manual: bool = False


class CollabSimulateRequest(BaseModel):
    context: Optional[str] = None
    research_brief: Optional[ResearchBrief] = None
    user_background: str = ""
    depth: int = Field(default=2, ge=1, le=5)
    branching: int = Field(default=3, ge=1, le=5)
    beam: int = Field(default=2, ge=1, le=4)
    adversary_enabled: Optional[bool] = None
    trajectory_enabled: Optional[bool] = None
    pacer_enabled: Optional[bool] = None
    sync_clocks: bool = False


class CollabResearchRequest(BaseModel):
    context: Optional[str] = None
    user_queries: Optional[List[str]] = None


class CollabPlotRequest(BaseModel):
    context: Optional[str] = None
    research_brief: ResearchBrief
    user_background: str = ""
    mode: Literal["continue", "rewrite"] = "continue"
    simulation: str = ""


class CollabLanguageRequest(BaseModel):
    context: Optional[str] = None
    research_brief: ResearchBrief
    plot_outline: PlotOutline
    user_plot_guidance: str = ""
    mode: Literal["continue", "rewrite"] = "continue"


class CollabRedteamRequest(BaseModel):
    context: Optional[str] = None
    draft: str = Field(..., min_length=1)
    user_feedback: str = ""


class CollabReviseRequest(BaseModel):
    context: Optional[str] = None
    draft: str = Field(..., min_length=1)
    redteam_report: RedteamReport
    user_feedback: str = ""


class CollabAppendRequest(BaseModel):
    text: str = Field(..., min_length=1)


def _collab_context(memory: DocumentMemory, override: Optional[str]) -> str:
    ctx = (override.strip() if override and override.strip() else memory.get_context_for_continuation().strip())
    if not ctx:
        ctx = memory.setting_text.strip()
    if not ctx:
        raise HTTPException(status_code=400, detail="作品正文与设定均为空，无法启动协作流水线。")
    return ctx


def _compute_work_trajectory(memory: DocumentMemory, source: str = "document") -> Dict[str, Any]:
    """实时从当前正文或共创定稿计算 Takens 低维状态轨迹（零陈旧缓存）。"""
    observer = DeterministicTakensObserver()
    actual_source = "cocreation" if source == "cocreation" else "document"
    if actual_source == "cocreation":
        session = _load_cocreation(memory)
        base_segs = split_narrative_segments(session.base_context, max_segments=2)
        turn_segs = [t.final_text for t in session.turns if t.final_text.strip()]
        segments = base_segs + turn_segs
    else:
        segments = split_narrative_segments(memory.document_text, max_segments=6)
    snaps = observer.observe_text_segments(segments)
    strip = observer.format_delay_strip(snaps) if memory.trajectory_enabled else ""
    return {
        "enabled": bool(memory.trajectory_enabled),
        "source": actual_source,
        "segment_count": len(segments),
        "snapshots": [s.model_dump() for s in snaps],
        "strip": strip,
    }


@router.get("/works/{work_id}/trajectory")
def get_work_trajectory(
    work_id: str,
    source: Literal["document", "cocreation"] = Query(default="document"),
) -> Dict[str, Any]:
    """实时观测作品正文或共创定稿的低维可观测量延迟状态轨迹。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    return _compute_work_trajectory(memory, source=source)


@router.put("/works/{work_id}/trajectory")
def update_work_trajectory(work_id: str, body: TrajectoryConfigRequest) -> Dict[str, Any]:
    """切换作品的低维状态轨迹开关并保存。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    memory.trajectory_enabled = bool(body.enabled)
    memory.metadata["updated_at"] = datetime.now().isoformat()
    store.save_work(work_id, memory)
    return _compute_work_trajectory(memory, source="document")


def _compute_work_pacer(memory: DocumentMemory, source: str = "document") -> Dict[str, Any]:
    """实时从当前正文或共创定稿评估相变节拍器状态（无陈旧缓存）。"""
    pacer = MonteiroBifurcationPacer()
    actual_source = "cocreation" if source == "cocreation" else "document"
    if actual_source == "cocreation":
        session = _load_cocreation(memory)
        base_segs = split_narrative_segments(session.base_context, max_segments=2)
        turn_segs = [t.final_text for t in session.turns if t.final_text.strip()]
        segments = base_segs + turn_segs
    else:
        segments = split_narrative_segments(memory.document_text, max_segments=8)

    clocks = memory.adversary_clocks if memory.adversary_enabled else None
    global_on = is_global_pacer_enabled()
    effective_on = bool(memory.pacer_enabled and global_on)
    st = pacer.evaluate_from_prose(
        segments, active_clocks=clocks, manual_s=memory.pacer_manual_s
    )
    prompt_preview = (
        pacer.format_pacer_prompt(st, enabled=effective_on)
        if (segments or memory.pacer_manual_s is not None)
        else ""
    )
    return {
        **st.to_public_dict(enabled=effective_on),
        "local_enabled": bool(memory.pacer_enabled),
        "global_enabled": global_on,
        "source": actual_source,
        "segment_count": len(segments),
        "prompt_preview": prompt_preview,
    }


@router.get("/works/{work_id}/pacer")
def get_work_pacer(
    work_id: str,
    source: Literal["document", "cocreation"] = Query(default="document"),
) -> Dict[str, Any]:
    """实时评估作品的相变节拍器（测试特性）压力参数与分岔相区。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    return _compute_work_pacer(memory, source=source)


@router.put("/works/{work_id}/pacer")
def update_work_pacer(work_id: str, body: PacerConfigRequest) -> Dict[str, Any]:
    """更新作品的相变节拍器开关或手动压力覆盖值。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if body.enabled is not None:
        memory.pacer_enabled = bool(body.enabled)
    if body.clear_manual:
        memory.pacer_manual_s = None
    elif body.manual_s is not None:
        memory.pacer_manual_s = round(max(0.0, min(1.0, float(body.manual_s))), 2)
    memory.metadata["updated_at"] = datetime.now().isoformat()
    store.save_work(work_id, memory)
    return _compute_work_pacer(memory, source="document")


@router.get("/works/{work_id}/adversary")
def get_work_adversary(work_id: str) -> Dict[str, Any]:
    """获取作品的反派 / 势力耦合时钟（作者视角完整返回）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    return {
        "enabled": bool(memory.adversary_enabled),
        "clocks": [c.model_dump() for c in (memory.adversary_clocks or [])],
    }


@router.put("/works/{work_id}/adversary")
def update_work_adversary(work_id: str, body: AdversaryConfigRequest) -> Dict[str, Any]:
    """更新作品的反派 / 势力时钟开关与列表（上限 6 条）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    if body.enabled is not None:
        memory.adversary_enabled = bool(body.enabled)
    if body.clocks is not None:
        if len(body.clocks) > 6:
            raise HTTPException(status_code=400, detail="单部作品最多维护 6 条耦合势力时钟。")
        cleaned: List[AdversaryClock] = []
        for clk in body.clocks:
            name = clk.name.strip()
            if not name:
                continue
            cleaned.append(
                clk.model_copy(
                    update={
                        "name": name,
                        "progress": max(0, min(clk.progress, clk.max_segments)),
                    }
                )
            )
        memory.adversary_clocks = cleaned
    memory.metadata["updated_at"] = datetime.now().isoformat()
    store.save_work(work_id, memory)
    return {
        "enabled": bool(memory.adversary_enabled),
        "clocks": [c.model_dump() for c in (memory.adversary_clocks or [])],
    }


@router.post("/works/{work_id}/adversary/seed")
def seed_work_adversary(work_id: str) -> Dict[str, Any]:
    """从作品的世界 Wiki / 知识图谱 / 设定中确定性锚定提取势力时钟（零幻觉）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    seeded = seed_adversary_clocks(
        world_wiki=memory.world_wiki,
        kg=memory.knowledge_graph,
        scenario=memory.setting_text or memory.document_text[:1500],
    )
    existing_names = {c.name for c in (memory.adversary_clocks or [])}
    added = 0
    for clk in seeded:
        if clk.name not in existing_names and len(memory.adversary_clocks) < 6:
            memory.adversary_clocks.append(clk)
            existing_names.add(clk.name)
            added += 1
    if added:
        memory.metadata["updated_at"] = datetime.now().isoformat()
        store.save_work(work_id, memory)
    return {
        "enabled": bool(memory.adversary_enabled),
        "added": added,
        "clocks": [c.model_dump() for c in (memory.adversary_clocks or [])],
    }


@router.post("/works/{work_id}/collab/simulate")
def collab_simulate(work_id: str, body: CollabSimulateRequest) -> Dict[str, Any]:
    """世界推演（WorldSimulationAgent）：束搜索生成候选节拍轨迹（含耦合反派时钟）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    _understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    client = _require_llm_client()
    adv_on = memory.adversary_enabled if body.adversary_enabled is None else bool(body.adversary_enabled)
    traj_on = memory.trajectory_enabled if body.trajectory_enabled is None else bool(body.trajectory_enabled)
    pacer_on = memory.pacer_enabled if body.pacer_enabled is None else bool(body.pacer_enabled)
    agent = WorldSimulationAgent(client, world_wiki=memory.world_wiki)
    result = _call_llm(
        lambda: agent.run(
            context=ctx,
            research_brief=body.research_brief,
            user_background=body.user_background,
            reference=reference_ctx,
            style=style_ctx,
            depth=body.depth,
            branching=body.branching,
            beam=body.beam,
            adversary_clocks=memory.adversary_clocks if memory.adversary_clocks else None,
            adversary_enabled=adv_on,
            trajectory_enabled=traj_on,
            pacer_enabled=pacer_on,
            pacer_manual_s=memory.pacer_manual_s,
        )
    )
    if body.sync_clocks and result.adversary_clocks:
        memory.adversary_clocks = [AdversaryClock(**c) for c in result.adversary_clocks]
    memory.record("world_simulation", input_summary=f"depth={body.depth}", output_summary=f"{len(result.beats)} 拍")
    store.save_work(work_id, memory)
    return {"simulation": result.model_dump(), "context_text": result.to_context()}


@router.post("/works/{work_id}/collab/research")
def collab_research(work_id: str, body: CollabResearchRequest) -> Dict[str, Any]:
    """协作阶段 1：ResearchAgent 联网调研，输出知识简报。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)
    brief = _call_llm(lambda: pipeline.run_research(ctx, user_queries=body.user_queries))
    return {"research_brief": brief.model_dump()}


@router.post("/works/{work_id}/collab/plot")
def collab_plot(work_id: str, body: CollabPlotRequest) -> Dict[str, Any]:
    """协作阶段 2：PlotAgent 情节与风格编排。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    if memory.adversary_enabled and memory.adversary_clocks:
        adv_ctx = CoupledMapAdversaryEngine().format_prompt_context(memory.adversary_clocks, god_view=True)
        if adv_ctx:
            reference_ctx = f"{reference_ctx}\n\n{adv_ctx}".strip() if reference_ctx else adv_ctx
    traj_ctx = build_prose_trajectory_context(
        ctx,
        enabled=memory.trajectory_enabled,
        override_hint=body.user_background,
    )
    if traj_ctx:
        reference_ctx = f"{reference_ctx}\n\n{traj_ctx}".strip() if reference_ctx else traj_ctx
    pacer_ctx = build_prose_pacer_context(
        ctx,
        enabled=memory.pacer_enabled,
        active_clocks=(memory.adversary_clocks if memory.adversary_enabled else None),
        manual_s=memory.pacer_manual_s,
        override_hint=body.user_background,
    )
    if pacer_ctx:
        reference_ctx = f"{reference_ctx}\n\n{pacer_ctx}".strip() if reference_ctx else pacer_ctx
    if understanding:
        ctx = f"【已确认的文本理解】\n{understanding}\n\n【原文上下文】\n{ctx}"
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)
    outline = _call_llm(
        lambda: pipeline.run_plot(
            ctx,
            body.research_brief,
            user_background=body.user_background,
            reference=reference_ctx,
            style=style_ctx,
            mode=body.mode,
            simulation=body.simulation,
        )
    )
    return {"plot_outline": outline.model_dump()}


@router.post("/works/{work_id}/collab/language")
def collab_language(work_id: str, body: CollabLanguageRequest) -> Dict[str, Any]:
    """协作阶段 3：LanguageAgent 成文 + 符号逻辑校验与修正。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    if understanding:
        ctx = f"【已确认的文本理解】\n{understanding}\n\n【原文上下文】\n{ctx}"
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)
    result = _call_llm(
        lambda: pipeline.run_from_plot(
            ctx,
            body.research_brief,
            body.plot_outline,
            user_plot_guidance=body.user_plot_guidance,
            reference=reference_ctx,
            style=style_ctx,
            mode=body.mode,
        )
    )
    memory.record("collab_language", input_summary=f"mode={body.mode}", output_summary=f"{len(result.draft_text)} 字")
    store.save_work(work_id, memory)
    return result.model_dump()


@router.post("/works/{work_id}/collab/redteam")
def collab_redteam(work_id: str, body: CollabRedteamRequest) -> Dict[str, Any]:
    """协作阶段 4a：RedteamAgent 结合用户打回意见挑刺审稿。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    _understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)
    report = _call_llm(
        lambda: pipeline.run_redteam(
            ctx,
            body.draft,
            user_feedback=body.user_feedback,
            reference=reference_ctx,
            style=style_ctx,
        )
    )
    return {"redteam_report": report.model_dump()}


@router.post("/works/{work_id}/collab/revise")
def collab_revise(work_id: str, body: CollabReviseRequest) -> Dict[str, Any]:
    """协作阶段 4b：LanguageAgent 按 Redteam 意见修改并重新校验。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    ctx = _collab_context(memory, body.context)
    _understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)
    revised, violations = _call_llm(
        lambda: pipeline.run_revise(
            ctx,
            body.draft,
            body.redteam_report,
            user_feedback=body.user_feedback,
            reference=reference_ctx,
            style=style_ctx,
        )
    )
    memory.record("collab_revise", input_summary=f"{len(body.draft)} 字", output_summary=f"{len(revised)} 字")
    store.save_work(work_id, memory)
    return {
        "draft_text": revised,
        "violations": [v.model_dump() for v in violations],
        "is_valid": not violations,
    }


@router.post("/works/{work_id}/collab/append")
def collab_append(work_id: str, body: CollabAppendRequest) -> Dict[str, Any]:
    """将协作流水线产出的定稿追加到作品主文本。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    memory.append_text(body.text.strip())
    memory.record("collab_append", input_summary="采纳协作定稿", output_summary=f"{len(body.text.strip())} 字")
    store.save_work(work_id, memory)
    return _serialize_document(entry, memory)


# -------------------- 共创续写（CoCreationSession） --------------------


class CoCreationTurnRequest(BaseModel):
    user_prompt: str = Field(..., min_length=1)
    mode: Literal["continue", "rewrite"] = "continue"
    use_research: bool = False


class CoCreationEditRequest(BaseModel):
    edited_text: str = Field(..., min_length=1)


class CoCreationRegenerateRequest(BaseModel):
    use_research: bool = False


class CoCreationApplyRequest(BaseModel):
    clear_after: bool = False


@router.get("/works/{work_id}/cocreation")
def get_cocreation(work_id: str) -> Dict[str, Any]:
    """获取当前作品的共创续写会话。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    session = _load_cocreation(memory)
    return _serialize_cocreation(session)


@router.post("/works/{work_id}/cocreation/reset")
def reset_cocreation(work_id: str) -> Dict[str, Any]:
    """以当前作品正文重置共创续写会话。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    session = CoCreationSession(base_context=memory.document_text)
    _save_cocreation(memory, session)
    store.save_work(work_id, memory)
    return _serialize_cocreation(session)


@router.post("/works/{work_id}/cocreation/turn")
def cocreation_turn(work_id: str, body: CoCreationTurnRequest) -> Dict[str, Any]:
    """执行一轮共创：用户走向提示 → 三智能体成文 → 记入会话。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    session = _load_cocreation(memory)
    if not session.base_context.strip() and memory.document_text.strip():
        session.base_context = memory.document_text

    ctx = session.build_context() or memory.setting_text.strip() or body.user_prompt.strip()
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    live_segments = (
        split_narrative_segments(session.base_context, max_segments=2)
        + [t.final_text for t in session.turns if t.final_text.strip()]
    )
    traj_ctx = build_prose_trajectory_context(
        live_segments,
        enabled=memory.trajectory_enabled,
        override_hint=body.user_prompt.strip(),
    )
    if traj_ctx:
        reference_ctx = f"{reference_ctx}\n\n{traj_ctx}".strip() if reference_ctx else traj_ctx
    pacer_ctx = build_prose_pacer_context(
        live_segments,
        enabled=memory.pacer_enabled,
        active_clocks=(memory.adversary_clocks if memory.adversary_enabled else None),
        manual_s=memory.pacer_manual_s,
        override_hint=body.user_prompt.strip(),
    )
    if pacer_ctx:
        reference_ctx = f"{reference_ctx}\n\n{pacer_ctx}".strip() if reference_ctx else pacer_ctx
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)

    def _run_turn():
        if body.use_research:
            brief = pipeline.run_research(ctx)
        else:
            brief = ResearchBrief(topic=body.user_prompt.strip()[:40])
        full_ctx = (
            f"【已确认的文本理解】\n{understanding}\n\n{ctx}"
            if understanding
            else ctx
        )
        outline = pipeline.run_plot(
            full_ctx,
            brief,
            user_background=f"本轮用户走向提示：{body.user_prompt.strip()}",
            reference=reference_ctx,
            style=style_ctx,
            mode=body.mode,
        )
        return pipeline.run_from_plot(
            full_ctx,
            brief,
            outline,
            user_plot_guidance=body.user_prompt.strip(),
            reference=reference_ctx,
            style=style_ctx,
            mode=body.mode,
        )

    result = _call_llm(_run_turn)
    turn = session.add_turn(
        user_prompt=body.user_prompt.strip(),
        generated_text=result.draft_text,
        violations=result.violations,
    )
    _save_cocreation(memory, session)
    memory.record("cocreation_turn", input_summary=body.user_prompt.strip()[:30], output_summary=f"第{turn.turn_index}轮 {len(result.draft_text)} 字")
    store.save_work(work_id, memory)
    return {
        "turn": {**turn.model_dump(), "final_text": turn.final_text, "is_edited": turn.is_edited},
        "session": _serialize_cocreation(session),
    }


@router.put("/works/{work_id}/cocreation/turns/{turn_index}")
def cocreation_edit_turn(work_id: str, turn_index: int, body: CoCreationEditRequest) -> Dict[str, Any]:
    """记录用户对某一共创轮次的修改（将自动进入后续轮次上下文）。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    session = _load_cocreation(memory)
    if session.get_turn(turn_index) is None:
        raise HTTPException(status_code=404, detail=f"未找到第 {turn_index} 轮共创记录。")
    edited = session.record_edit(turn_index, body.edited_text)
    _save_cocreation(memory, session)
    store.save_work(work_id, memory)
    return {"edited": edited, "session": _serialize_cocreation(session)}


@router.post("/works/{work_id}/cocreation/turns/{turn_index}/regenerate")
def cocreation_regenerate_turn(
    work_id: str, turn_index: int, body: CoCreationRegenerateRequest
) -> Dict[str, Any]:
    """重新生成最新一轮共创文段。"""
    store = get_work_store()
    _entry, memory = _load_work(store, work_id)
    session = _load_cocreation(memory)
    if not session.turns or session.turns[-1].turn_index != turn_index:
        raise HTTPException(status_code=400, detail="仅支持重新生成最新一轮共创文段。")

    last_prompt = session.turns[-1].user_prompt
    # 用不含最后一轮的上下文重生成
    prior = CoCreationSession(base_context=session.base_context)
    prior.turns = list(session.turns[:-1])
    ctx = prior.build_context() or memory.setting_text.strip() or last_prompt
    understanding, reference_ctx, style_ctx = _resolve_injection_context(memory)
    live_segments = (
        split_narrative_segments(prior.base_context, max_segments=2)
        + [t.final_text for t in prior.turns if t.final_text.strip()]
    )
    traj_ctx = build_prose_trajectory_context(
        live_segments,
        enabled=memory.trajectory_enabled,
        override_hint=last_prompt,
    )
    if traj_ctx:
        reference_ctx = f"{reference_ctx}\n\n{traj_ctx}".strip() if reference_ctx else traj_ctx
    pacer_ctx = build_prose_pacer_context(
        live_segments,
        enabled=memory.pacer_enabled,
        active_clocks=(memory.adversary_clocks if memory.adversary_enabled else None),
        manual_s=memory.pacer_manual_s,
        override_hint=last_prompt,
    )
    if pacer_ctx:
        reference_ctx = f"{reference_ctx}\n\n{pacer_ctx}".strip() if reference_ctx else pacer_ctx
    client = _require_llm_client()
    pipeline = CollaborativeWritingPipeline(client, world_wiki=memory.world_wiki)

    def _rerun():
        brief = pipeline.run_research(ctx) if body.use_research else ResearchBrief(topic=last_prompt[:40])
        full_ctx = f"【已确认的文本理解】\n{understanding}\n\n{ctx}" if understanding else ctx
        outline = pipeline.run_plot(
            full_ctx,
            brief,
            user_background=f"本轮用户走向提示：{last_prompt}",
            reference=reference_ctx,
            style=style_ctx,
        )
        return pipeline.run_from_plot(
            full_ctx,
            brief,
            outline,
            user_plot_guidance=last_prompt,
            reference=reference_ctx,
            style=style_ctx,
        )

    result = _call_llm(_rerun)
    session.replace_generated(turn_index, result.draft_text, violations=result.violations)
    _save_cocreation(memory, session)
    store.save_work(work_id, memory)
    turn = session.turns[-1]
    return {
        "turn": {**turn.model_dump(), "final_text": turn.final_text, "is_edited": turn.is_edited},
        "session": _serialize_cocreation(session),
    }


@router.post("/works/{work_id}/cocreation/apply")
def cocreation_apply(work_id: str, body: CoCreationApplyRequest) -> Dict[str, Any]:
    """将共创产生的正文追加至作品主文本，可选清空共创轮次。"""
    store = get_work_store()
    entry, memory = _load_work(store, work_id)
    session = _load_cocreation(memory)
    story = session.story_text().strip()
    if not story:
        raise HTTPException(status_code=400, detail="当前没有可追加的共创正文。")
    memory.append_text(story)
    if body.clear_after:
        session = CoCreationSession(base_context=memory.document_text)
        _save_cocreation(memory, session)
    memory.record("cocreation_apply", input_summary=f"{len(session.turns)} 轮", output_summary=f"追加 {len(story)} 字")
    store.save_work(work_id, memory)
    return {
        "document": _serialize_document(entry, memory),
        "session": _serialize_cocreation(session),
    }
