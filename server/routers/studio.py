"""写作工坊（Studio）REST API 路由（前缀 /api/studio）。

v1 范围（普通 JSON/表单请求，无流式）：
- 作品管理（WorkStore）：列表 / 新建 / 激活 / 重命名 / 删除
- 主文本与设定文本：GET / PUT document_text 与 setting_text
- .docx 上传 / 下载（DocxIO）
- 快照管理：列表 / 创建 / 恢复 / 删除
- 世界 wiki：生成 / 按主文本更新 / 天意干预（按设定文本更新）/ 对话维护 / 体检 / 批量修复 / Markdown 可逆编辑 / 页面 CRUD
- 写作工具：设定评价、续写、优化、文生图提示词、集群审议

暂不纳入 v1：三智能体协作流水线、共创续写、世界推演。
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
from writing_assistant.agents import (
    ContinuationAgent,
    ImagePromptAgent,
    SettingFeedbackAgent,
    WritingOptimizer,
)
from writing_assistant.council_agents import EditorCouncilAgent
from writing_assistant.docx_io import DocxIO
from writing_assistant.llm_client import LLMError
from writing_assistant.memory import DocumentMemory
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
    client = _require_llm_client()
    agent = SettingFeedbackAgent(client)
    feedback = _call_llm(lambda: agent.run(text, understanding=body.understanding))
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
    client = _require_llm_client()
    agent = ContinuationAgent(
        client,
        max_iterations=body.max_iterations,
        world_wiki=memory.world_wiki,
    )
    result = _call_llm(
        lambda: agent.run(
            context=context,
            understanding=body.understanding,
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
            understanding=body.understanding,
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
    client = _require_llm_client()
    agent = ImagePromptAgent(client)
    prompts = _call_llm(
        lambda: agent.run(
            setting_text=text,
            image_type=body.image_type,
            target_model=body.target_model,
            count=body.count,
            understanding=body.understanding,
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
    client = _require_llm_client()
    agent = EditorCouncilAgent(client)
    report = _call_llm(lambda: agent.run(text=text, understanding=body.understanding))
    memory.record("editor_council", input_summary=f"{len(text)} 字", output_summary=f"评分 {report.overall_score}/10")
    store.save_work(work_id, memory)
    return report.model_dump()
