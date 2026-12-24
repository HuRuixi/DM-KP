"""规则集与模组路由：内置规则集列表、随机建卡与原创模组读取。"""

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from server.deps import build_wiki_agent, get_user_preset_wikis_dir, get_work_store, require_client
from trpg.models import CharacterSheet
from trpg.preset_wikis import (
    PresetWikiDef,
    delete_user_preset_wiki,
    list_preset_wikis,
    load_preset_wiki,
    preset_wiki_summary,
    save_user_preset_wiki,
)
from trpg.rules import RULESETS, get_ruleset, list_rulesets
from trpg.rules.cpred import (
    build_cpred_role_sheet,
    list_cpred_role_templates,
    validate_cpred_sheet_budget,
)
from writing_assistant import WikiPage, WorldWiki

router = APIRouter(prefix="/api", tags=["rulesets", "modules"])


class RandomSheetRequest(BaseModel):
    """随机建卡请求体。"""

    name: str = Field(default="无名冒险者", description="角色姓名")


class TemplateSheetRequest(BaseModel):
    """按职业模板建卡请求体。"""

    name: str = Field(default="", description="角色姓名")
    role_id: str = Field(..., description="职业模板 ID（如 solo / netrunner）")


class ValidateSheetRequest(BaseModel):
    """角色表预算校验请求体。"""

    sheet: Dict[str, Any] = Field(..., description="待校验的角色表 JSON 对象")
    mode: str = Field(default="lite", description="预算模式：lite / standard")


# -------------------- 规则集 --------------------


@router.get("/rulesets")
def get_rulesets() -> List[dict]:
    """返回全部内置规则集元数据。"""
    return list_rulesets()


@router.post("/rulesets/{ruleset_id}/sheet/random")
def create_random_sheet(ruleset_id: str, body: RandomSheetRequest) -> dict:
    """按指定规则集随机生成一张可用角色表。"""
    key = (ruleset_id or "").strip().lower()
    if key not in RULESETS:
        raise HTTPException(status_code=404, detail=f"未知规则集：{ruleset_id}")
    ruleset = get_ruleset(key)
    name = body.name.strip() or "无名冒险者"
    return ruleset.random_sheet(name).model_dump()


@router.get("/rulesets/{ruleset_id}/templates")
def get_ruleset_templates(ruleset_id: str) -> List[dict]:
    """返回指定规则集内置的职业建卡模板列表。"""
    key = (ruleset_id or "").strip().lower()
    if key not in RULESETS:
        raise HTTPException(status_code=404, detail=f"未知规则集：{ruleset_id}")
    if key in ("cpred", "cpred2049"):
        return list_cpred_role_templates()
    return []


@router.post("/rulesets/{ruleset_id}/sheet/template")
def create_sheet_from_template(ruleset_id: str, body: TemplateSheetRequest) -> dict:
    """按指定规则集与职业模板生成角色表。"""
    key = (ruleset_id or "").strip().lower()
    if key not in RULESETS:
        raise HTTPException(status_code=404, detail=f"未知规则集：{ruleset_id}")
    if key not in ("cpred", "cpred2049"):
        raise HTTPException(status_code=400, detail=f"规则集「{ruleset_id}」暂未提供职业建卡模板")
    try:
        sheet = build_cpred_role_sheet(body.name, body.role_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if key == "cpred2049":
        sheet.ruleset = "cpred2049"
    return sheet.model_dump()


@router.post("/rulesets/{ruleset_id}/sheet/validate")
def validate_ruleset_sheet(ruleset_id: str, body: ValidateSheetRequest) -> dict:
    """校验角色表属性与技能点预算。"""
    key = (ruleset_id or "").strip().lower()
    if key not in RULESETS:
        raise HTTPException(status_code=404, detail=f"未知规则集：{ruleset_id}")
    try:
        sheet = CharacterSheet(**body.sheet)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"角色表格式无效：{exc}") from exc
    if key in ("cpred", "cpred2049"):
        return validate_cpred_sheet_budget(sheet, ruleset_mode=body.mode)
    return {
        "valid": True,
        "mode": body.mode or "lite",
        "attr_total": sum(sheet.attributes.values()) if sheet.attributes else 0,
        "attr_budget": None,
        "skill_total": sum(sheet.skills.values()) if sheet.skills else 0,
        "skill_budget_max": None,
        "issues": [],
        "warnings": [],
    }


# -------------------- 原创模组 --------------------


@router.get("/modules")
def get_modules() -> List[dict]:
    """返回原创模组摘要列表（不包含私密信息 secrets）。"""
    try:
        from trpg import modules as mod_pkg
    except ImportError:
        return []
    items = mod_pkg.list_modules()
    cleaned: List[dict] = []
    for item in items:
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        data.pop("secrets", None)
        cleaned.append(data)
    return cleaned


@router.get("/modules/{module_id}")
def get_module_detail(module_id: str) -> dict:
    """返回指定模组详情（剥离 secrets，防止向玩家剧透）。"""
    try:
        from trpg import modules as mod_pkg
    except ImportError:
        raise HTTPException(status_code=404, detail="模组系统尚未初始化")
    module = mod_pkg.load_module(module_id) if hasattr(mod_pkg, "load_module") else mod_pkg.get_module(module_id)
    if module is None:
        raise HTTPException(status_code=404, detail=f"未找到模组：{module_id}")
    data = module.model_dump() if hasattr(module, "model_dump") else dict(module)
    data.pop("secrets", None)
    return data


# -------------------- 预埋基础世界观 Wiki --------------------


class CreatePresetWikiRequest(BaseModel):
    """新增/导入预埋基础世界观 Wiki 请求体。

    支持三种方式（按优先级）：
    1. work_id：从写作工坊已有作品的 WorldWiki 复制
    2. raw_json：导入标准 PresetWikiDef 或 WorldWiki JSON 字符串
    3. content / pages：由标题、规则集与文本/Markdown/页面列表直接创建（可选 use_llm 自动拆页）
    """

    id: str = Field(default="", description="可选自定义 ID")
    title: str = Field(default="", description="世界观名称")
    ruleset: str = Field(default="freeform", description="适配规则集 ID")
    description: str = Field(default="", description="简介")
    content: str = Field(default="", description="纯文本或 <!--wiki--> 可逆 Markdown")
    raw_json: str = Field(default="", description="可选：JSON 字符串导入")
    work_id: str = Field(default="", description="可选：从写作工坊作品导入")
    pages: Optional[List[Dict[str, Any]]] = Field(default=None, description="可选：直接传入页面数组")
    use_llm: bool = Field(default=False, description="是否调用 LLM 将纯文本自动拆分为多页 Wiki")


@router.get("/preset-wikis")
def get_preset_wikis(ruleset: Optional[str] = Query(default=None, description="按规则集筛选")) -> List[dict]:
    """返回预埋基础世界观 Wiki 摘要列表（内置 + 玩家自定义）。"""
    return list_preset_wikis(ruleset=ruleset, extra_dir=get_user_preset_wikis_dir())


@router.get("/preset-wikis/{preset_id}")
def get_preset_wiki_detail(preset_id: str) -> dict:
    """返回指定预埋基础世界观 Wiki 详情（含页面列表）。"""
    try:
        preset = load_preset_wiki(preset_id, extra_dir=get_user_preset_wikis_dir())
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "id": preset.id,
        "title": preset.title,
        "ruleset": preset.ruleset,
        "description": preset.description,
        "page_count": len(preset.pages),
        "pages": [{**p.model_dump(), "page_id": p.normalized_id()} for p in preset.pages],
    }


@router.post("/preset-wikis")
def create_preset_wiki(body: CreatePresetWikiRequest) -> dict:
    """玩家新增/导入自定义预埋基础世界观 Wiki。"""
    ruleset_id = (body.ruleset or "freeform").strip().lower()
    if ruleset_id not in RULESETS:
        ruleset_id = "freeform"

    title = body.title.strip()
    description = body.description.strip()
    pages: List[WikiPage] = []

    if body.work_id.strip():
        work_store = get_work_store()
        wid = body.work_id.strip()
        if not work_store.work_dir(wid).is_dir():
            raise HTTPException(status_code=404, detail=f"未找到作品：{wid}")
        _, memory = work_store.load_work(wid)
        if memory.world_wiki is None or not memory.world_wiki.pages:
            raise HTTPException(status_code=400, detail="该作品尚未生成世界 Wiki，无法转为预埋世界观。")
        title = title or memory.world_wiki.title or memory.metadata.get("title") or wid
        description = description or f"从写作工坊作品「{title}」导入的预埋世界观。"
        pages = [WikiPage(**p.model_dump()) for p in memory.world_wiki.pages]
    elif body.raw_json.strip():
        try:
            data = json.loads(body.raw_json)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"JSON 解析失败：{exc}") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="JSON 根节点必须为对象")
        raw_pages = data.get("pages")
        if not isinstance(raw_pages, list) or not raw_pages:
            raise HTTPException(status_code=400, detail="JSON 中缺少非空的 pages 数组")
        title = title or str(data.get("title") or "导入世界观").strip()
        description = description or str(data.get("description") or "").strip()
        if not body.ruleset or body.ruleset == "freeform":
            candidate_rs = str(data.get("ruleset") or "").strip().lower()
            if candidate_rs in RULESETS:
                ruleset_id = candidate_rs
        for item in raw_pages:
            if isinstance(item, dict):
                pages.append(WikiPage(**item))
    elif body.pages:
        for item in body.pages:
            pages.append(WikiPage(**item))
        title = title or "自定义世界观"
    elif body.content.strip():
        raw_text = body.content.strip()
        title = title or "自定义世界观"
        if "<!--wiki" in raw_text:
            try:
                parsed = WorldWiki.from_markdown_editable(raw_text, title=title)
                pages = list(parsed.pages)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Wiki Markdown 解析失败：{exc}") from exc
        elif body.use_llm:
            client = require_client()
            agent = build_wiki_agent(client)
            if agent is None:
                raise HTTPException(status_code=503, detail="LLM 未配置，无法自动拆页")
            generated = agent.generate(raw_text)
            pages = list(generated.pages)
            if not description:
                description = f"由世界观文本自动生成的 {len(pages)} 页预埋设定。"
        else:
            pages = [
                WikiPage(
                    title=f"{title}总览",
                    category="概况",
                    content=raw_text,
                )
            ]
            if not description:
                description = raw_text[:80].replace("\n", " ")
    else:
        raise HTTPException(status_code=400, detail="请提供世界观文本、JSON、页面列表或写作工坊作品 ID。")

    if not pages:
        raise HTTPException(status_code=400, detail="未能解析出任何有效 Wiki 页面。")

    saved = save_user_preset_wiki(
        PresetWikiDef(
            id=body.id.strip(),
            title=title or "自定义世界观",
            ruleset=ruleset_id,
            description=description,
            pages=pages,
        ),
        user_dir=get_user_preset_wikis_dir(),
    )
    return preset_wiki_summary(saved, builtin=False)


@router.delete("/preset-wikis/{preset_id}")
def remove_preset_wiki(preset_id: str) -> dict:
    """删除玩家自定义的预埋世界观 Wiki（内置预埋不可删除）。"""
    ok = delete_user_preset_wiki(preset_id, user_dir=get_user_preset_wikis_dir())
    if not ok:
        raise HTTPException(status_code=400, detail="只能删除自定义预埋 Wiki，或该预埋不存在。")
    return {"ok": True}
