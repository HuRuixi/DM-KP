"""角色卡库路由：CRUD、SillyTavern JSON 导入与设定直出锻造。"""

from typing import List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from trpg import CharacterCard, forge_card, import_card

from ..deps import get_card_store, require_client

router = APIRouter(prefix="/api/cards", tags=["cards"])


class CardTextRequest(BaseModel):
    """文本输入请求（导入 ST JSON 或设定直出锻造）。"""

    text: str = Field(..., min_length=1, description="角色卡 JSON 或自由文本设定")


# -------------------- 角色卡导入与锻造 --------------------


@router.post("/import")
def import_card_endpoint(body: CardTextRequest) -> dict:
    """解析 SillyTavern 兼容角色卡 JSON（V1/V2/V3/Pygmalion），返回规整后的 CharacterCard。"""
    try:
        card = import_card(body.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return card.model_dump()


@router.post("/forge")
def forge_card_endpoint(body: CardTextRequest) -> dict:
    """根据自由文本设定调用 LLM 锻造 CharacterCard。"""
    client = require_client()
    try:
        card = forge_card(client, body.text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"角色卡锻造失败：{e}")
    return card.model_dump()


# -------------------- 角色卡 CRUD --------------------


@router.get("")
def list_cards() -> List[dict]:
    """列出库中全部角色卡（含核心字段与全量数据）。"""
    store = get_card_store()
    result: List[dict] = []
    for name in store.list_cards():
        card = store.load(name)
        if card is not None:
            result.append(card.model_dump())
    return result


@router.get("/{name}")
def get_card(name: str) -> dict:
    """按名称读取角色卡详情。"""
    card = get_card_store().load(name)
    if card is None:
        raise HTTPException(status_code=404, detail=f"未找到角色卡：{name}")
    return card.model_dump()


@router.put("/{name}")
def upsert_card(name: str, body: CharacterCard) -> dict:
    """新增或覆盖角色卡（以路径名为准，防名称不一致）。"""
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="角色卡名称不能为空")
    card = body.model_copy(update={"name": clean_name})
    get_card_store().save(card)
    return card.model_dump()


@router.delete("/{name}")
def delete_card(name: str) -> dict:
    """删除指定角色卡。"""
    deleted = get_card_store().delete(name)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到角色卡：{name}")
    return {"ok": True}
