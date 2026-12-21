"""规则集与模组路由：内置规则集列表、随机建卡与原创模组读取。"""

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from trpg.preset_wikis import list_preset_wikis, load_preset_wiki
from trpg.rules import RULESETS, get_ruleset, list_rulesets

router = APIRouter(prefix="/api", tags=["rulesets", "modules"])


class RandomSheetRequest(BaseModel):
    """随机建卡请求体。"""

    name: str = Field(default="无名冒险者", description="角色姓名")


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


@router.get("/preset-wikis")
def get_preset_wikis(ruleset: Optional[str] = Query(default=None, description="按规则集筛选")) -> List[dict]:
    """返回预埋基础世界观 Wiki 摘要列表（开放玩家浏览与导入）。"""
    return list_preset_wikis(ruleset=ruleset)


@router.get("/preset-wikis/{preset_id}")
def get_preset_wiki_detail(preset_id: str) -> dict:
    """返回指定预埋基础世界观 Wiki 详情（含页面列表）。"""
    try:
        preset = load_preset_wiki(preset_id)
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
