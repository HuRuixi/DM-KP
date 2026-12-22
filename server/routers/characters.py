"""统一角色库与多格式角色导入路由（前缀 /api/characters）。"""

from typing import List, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from trpg import (
    CharacterCard,
    CharacterKind,
    character_from_persona,
    character_from_wiki_page,
    character_to_persona,
    character_to_wiki_page,
    import_characters_from_bytes,
    import_characters_unified,
    load_module,
    normalize_character,
)

from ..deps import (
    get_character_library,
    get_client,
    get_trpg_store,
    get_work_store,
    is_fake_llm,
    is_llm_configured,
    require_client,
)

router = APIRouter(prefix="/api/characters", tags=["characters"])


class UnifiedImportRequest(BaseModel):
    """统一多格式角色文本导入请求体。"""

    content: str = Field(..., min_length=1, description="待导入的角色 JSON / .st 录卡串 / Markdown / Wiki / 自由设定")
    format: str = Field(
        default="auto",
        description="格式提示：auto / sillytavern / trpg_sheet / st_dice / markdown / wiki / unified / forge",
    )
    ruleset: str = Field(default="", description="可选规则集提示：coc7 / dnd5e / cpred / freeform")
    kind: str = Field(default="", description="可选角色定位：pc / companion / npc / any")
    save: bool = Field(default=True, description="解析成功后是否立即写入统一角色库")
    use_llm: bool = Field(default=False, description="格式无法识别时是否允许回退 LLM 设定直出锻造")
    generate_sheet: bool = Field(default=False, description="若无数值表且指定了规则集，是否自动随机建表")


class ImportFromSourceRequest(BaseModel):
    """跨模块批量提取并导入角色请求体（从模组 / 跑团存档 / 写作工坊作品）。"""

    source_type: Literal["module", "session", "work"] = Field(..., description="来源类型")
    source_id: str = Field(..., min_length=1, description="模组 ID / 会话 ID / 作品 ID")
    save: bool = Field(default=True, description="是否立即保存到统一角色库")


def _optional_client():
    if is_fake_llm() or is_llm_configured():
        try:
            return get_client()
        except Exception:
            return None
    return None


# -------------------- 统一角色导入接口 --------------------


@router.post("/import")
def import_characters_endpoint(body: UnifiedImportRequest) -> dict:
    """统一多格式角色导入（支持单条或批量 JSON / ST 卡 / .st 骰娘串 / Markdown / Wiki / LLM 锻造）。"""
    fmt = (body.format or "auto").strip().lower()
    client = require_client() if fmt == "forge" else (_optional_client() if body.use_llm else None)

    try:
        res = import_characters_unified(
            content=body.content,
            format_hint=fmt,
            ruleset_hint=body.ruleset,
            kind_hint=body.kind,
            client=client,
            use_llm=body.use_llm,
            generate_sheet=body.generate_sheet,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"角色导入失败：{exc}") from exc

    lib = get_character_library()
    saved_cards: List[CharacterCard] = []
    for c in res.characters:
        saved_cards.append(lib.save(c) if body.save else c)

    return {
        "imported": [c.model_dump() for c in saved_cards],
        "count": len(saved_cards),
        "detected_format": res.detected_format,
        "warnings": res.warnings,
        "saved": body.save,
    }


@router.post("/import-file")
async def import_characters_file_endpoint(
    file: UploadFile = File(...),
    format: str = Form(default="auto"),
    ruleset: str = Form(default=""),
    kind: str = Form(default=""),
    save: bool = Form(default=True),
    use_llm: bool = Form(default=False),
    generate_sheet: bool = Form(default=False),
) -> dict:
    """统一角色文件上传导入（支持 .png SillyTavern 角色卡图片、.json、.md、.txt）。"""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")

    fmt = (format or "auto").strip().lower()
    client = require_client() if fmt == "forge" else (_optional_client() if use_llm else None)

    try:
        res = import_characters_from_bytes(
            raw_bytes=raw,
            filename=file.filename or "",
            format_hint=fmt,
            ruleset_hint=ruleset,
            kind_hint=kind,
            client=client,
            use_llm=use_llm,
            generate_sheet=generate_sheet,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"文件角色导入失败：{exc}") from exc

    lib = get_character_library()
    saved_cards = [lib.save(c) if save else c for c in res.characters]
    return {
        "imported": [c.model_dump() for c in saved_cards],
        "count": len(saved_cards),
        "detected_format": res.detected_format,
        "warnings": res.warnings,
        "saved": save,
    }


@router.post("/import-from-source")
def import_characters_from_source(body: ImportFromSourceRequest) -> dict:
    """从内置模组、跑团存档或写作工坊作品中一键提取全部角色入库。"""
    extracted: List[CharacterCard] = []
    sid = body.source_id.strip()

    if body.source_type == "module":
        try:
            mod = load_module(sid)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if mod is None:
            raise HTTPException(status_code=404, detail=f"未找到模组：{sid}")
        if mod.persona and mod.persona.name.strip():
            pc_card = character_from_persona(
                mod.persona,
                kind="pc",
                tags=[mod.title, mod.ruleset.upper()],
                source_format="module",
            )
            extracted.append(normalize_character(pc_card, ruleset_hint=mod.ruleset))
        for comp in mod.companions:
            extracted.append(
                normalize_character(
                    comp.model_copy(update={"tags": list(dict.fromkeys([*comp.tags, mod.title]))}),
                    kind_hint="companion",
                    ruleset_hint=mod.ruleset,
                    source_format="module",
                )
            )

    elif body.source_type == "session":
        state = get_trpg_store().load_session(sid)
        if state is None:
            raise HTTPException(status_code=404, detail=f"未找到会话：{sid}")
        if state.persona and state.persona.name.strip():
            extracted.append(
                normalize_character(
                    character_from_persona(state.persona, kind="pc", tags=[state.title], source_format="session"),
                    ruleset_hint=state.ruleset,
                )
            )
        for comp in state.characters:
            extracted.append(
                normalize_character(comp, kind_hint="companion", ruleset_hint=state.ruleset, source_format="session")
            )

    elif body.source_type == "work":
        ws = get_work_store()
        if not ws.work_dir(sid).is_dir():
            raise HTTPException(status_code=404, detail=f"未找到作品：{sid}")
        _, memory = ws.load_work(sid)
        if memory.world_wiki is None:
            raise HTTPException(status_code=400, detail="该作品尚未建立世界 Wiki")
        role_pages = memory.world_wiki.pages_by_category("角色")
        if not role_pages:
            raise HTTPException(status_code=400, detail="该作品的世界 Wiki 中没有「角色」类页面")
        for page in role_pages:
            extracted.append(character_from_wiki_page(page, kind="any", source_format="work_wiki"))

    if not extracted:
        raise HTTPException(status_code=400, detail="未在指定来源中提取到任何角色")

    lib = get_character_library()
    saved = [lib.save(c) if body.save else c for c in extracted]
    return {
        "imported": [c.model_dump() for c in saved],
        "count": len(saved),
        "detected_format": f"source:{body.source_type}",
        "warnings": [],
        "saved": body.save,
    }


# -------------------- 统一角色库 CRUD 与视图转换 --------------------


@router.get("")
def list_characters(
    kind: Optional[str] = Query(default=None, description="按定位过滤：pc / companion / npc / any"),
    ruleset: Optional[str] = Query(default=None, description="按规则集过滤：coc7 / dnd5e / cpred / freeform"),
    q: Optional[str] = Query(default=None, description="关键词搜索"),
    tag: Optional[str] = Query(default=None, description="按标签过滤"),
) -> List[dict]:
    """查询统一角色库。"""
    cards = get_character_library().list_all(kind=kind, ruleset=ruleset, query=q, tag=tag)
    return [c.model_dump() for c in cards]


@router.get("/{char_id}")
def get_character(
    char_id: str,
    target_ruleset: Optional[str] = Query(default=None, description="可选：生成 Persona 视图时的目标规则集"),
) -> dict:
    """按 ID 或角色名获取角色详情，同时附带 Persona 与 WikiPage 转换视图。"""
    card = get_character_library().get(char_id)
    if card is None:
        raise HTTPException(status_code=404, detail=f"未找到角色：{char_id}")
    data = card.model_dump()
    data["as_persona"] = character_to_persona(card, target_ruleset=target_ruleset).model_dump()
    data["as_wiki_page"] = character_to_wiki_page(card).model_dump()
    return data


@router.post("")
def create_character(body: CharacterCard) -> dict:
    """新建或保存角色至统一角色库。"""
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="角色名不能为空")
    saved = get_character_library().save(body)
    return saved.model_dump()


@router.put("/{char_id}")
def upsert_character(char_id: str, body: CharacterCard) -> dict:
    """更新指定角色（若改名则自动清理旧同名文件）。"""
    lib = get_character_library()
    existing = lib.get(char_id)
    target_name = body.name.strip() or char_id.strip()
    if not target_name:
        raise HTTPException(status_code=400, detail="角色名不能为空")
    saved = lib.save(body.model_copy(update={"name": target_name}))
    if existing is not None and existing.name != saved.name:
        lib.delete(existing.name)
    return saved.model_dump()


@router.delete("/{char_id}")
def delete_character(char_id: str) -> dict:
    """从统一角色库删除角色。"""
    ok = get_character_library().delete(char_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"未找到角色：{char_id}")
    return {"ok": True}


@router.post("/from-persona")
def save_persona_to_library(
    name: str = Query(..., description="角色名"),
    kind: CharacterKind = Query(default="pc"),
    body: Optional[dict] = None,
) -> dict:
    """快捷将主角 Persona 保存入统一角色库。"""
    from trpg import Persona

    payload = dict(body or {})
    payload["name"] = name.strip() or payload.get("name", "主角")
    persona = Persona(**payload)
    card = character_from_persona(persona, kind=kind)
    saved = get_character_library().save(card)
    return saved.model_dump()
