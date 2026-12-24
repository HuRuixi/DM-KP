"""系统路由：健康检查与内存级 LLM 配置管理。"""

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import (
    get_experimental_features,
    get_llm_settings,
    is_fake_llm,
    is_llm_configured,
    update_experimental_features,
    update_llm_settings,
)

router = APIRouter(prefix="/api", tags=["system"])


class LLMSettingsUpdate(BaseModel):
    """LLM 配置更新请求体（仅在内存中生效，绝不写磁盘）。"""

    model_id: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None


class ExperimentalFeaturesUpdate(BaseModel):
    """实验性测试特性总开关更新请求体（内存级生效，即时覆盖全平台）。"""

    phase_pacer_enabled: Optional[bool] = None


# -------------------- 健康检查与设置 --------------------


@router.get("/health")
def health() -> dict:
    """服务健康检查与 LLM 可用状态。"""
    settings = get_llm_settings()
    return {
        "ok": True,
        "llm_configured": is_llm_configured(),
        "model": settings["model_id"],
        "fake": is_fake_llm(),
        "experimental_features": get_experimental_features(),
    }


@router.get("/settings/features")
def read_experimental_features() -> dict:
    """读取实验性测试特性总开关状态。"""
    return get_experimental_features()


@router.put("/settings/features")
def write_experimental_features(body: ExperimentalFeaturesUpdate) -> dict:
    """切换实验性测试特性总开关（即时生效）。"""
    return update_experimental_features(phase_pacer_enabled=body.phase_pacer_enabled)


@router.get("/settings/llm")
def read_llm_settings() -> dict:
    """读取当前 LLM 配置摘要（永不返回明文 API Key）。"""
    return get_llm_settings()


@router.put("/settings/llm")
def write_llm_settings(body: LLMSettingsUpdate) -> dict:
    """在内存中覆盖 LLM 配置（不落盘），返回脱敏后的最新配置。"""
    return update_llm_settings(
        model_id=body.model_id,
        base_url=body.base_url,
        api_key=body.api_key,
    )


@router.get("/trpg/graph")
def read_trpg_graph_spec() -> dict:
    """导出 LangGraph 跑团交互流程图元数据、四重门禁定义与 Mermaid 图。"""
    from trpg import get_trpg_graph_spec

    return get_trpg_graph_spec()
