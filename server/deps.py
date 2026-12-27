"""FastAPI 后端共享依赖与状态管理。

提供数据目录解析（支持 DMKP_DATA_DIR）、内存级 LLM 配置覆盖（支持 DMKP_FAKE_LLM=1，
绝不落盘、绝不泄露明文 Key）、持久化 Store 工厂、每会话并发锁及隐私字段剥离工具。
"""

import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

# 确保仓库根目录与 src/ 在 sys.path 中（支持直接 python -m server 或 TestClient 导入）
REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from trpg import CardStore, CharacterLibrary, SessionState, TRPGStore
from writing_assistant import DeepSeekClient, WorkStore, WorldWikiAgent


# -------------------- 数据目录 --------------------


def get_data_dir() -> Path:
    """返回数据根目录；可通过环境变量 DMKP_DATA_DIR 覆盖（默认仓库下 data/）。"""
    env_dir = os.getenv("DMKP_DATA_DIR", "").strip()
    base = Path(env_dir) if env_dir else (REPO_ROOT / "data")
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_trpg_dir() -> Path:
    """返回 TRPG 数据目录（<data_dir>/trpg）。"""
    p = get_data_dir() / "trpg"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_works_dir() -> Path:
    """返回写作工坊作品目录（<data_dir>/works）。"""
    p = get_data_dir() / "works"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_styles_dir() -> Path:
    """返回风格 skill 目录（<data_dir>/styles）。"""
    p = get_data_dir() / "styles"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_user_preset_wikis_dir() -> Path:
    """用户自定义预埋世界观 Wiki 目录（<data_dir>/trpg/preset_wikis）。"""
    p = get_trpg_dir() / "preset_wikis"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_trpg_store() -> TRPGStore:
    """构造指向当前数据目录的 TRPGStore。"""
    return TRPGStore(get_trpg_dir() / "sessions")


def get_card_store() -> CardStore:
    """构造指向当前数据目录的 CardStore。"""
    return CardStore(get_trpg_dir() / "cards")


def get_character_library() -> CharacterLibrary:
    """构造统一角色库（与 CardStore 共享底层目录，保证 100% 双向互通）。"""
    return CharacterLibrary(get_trpg_dir() / "cards")


def get_work_store() -> WorkStore:
    """构造指向当前数据目录的 WorkStore。"""
    return WorkStore(get_works_dir())


# -------------------- LLM 配置与客户端（仅内存覆盖） --------------------

_llm_lock = threading.Lock()
_llm_override: Dict[str, str] = {}
_cached_client: Optional[Any] = None
_cached_signature: Optional[tuple] = None


def is_fake_llm() -> bool:
    """是否强制启用 FakeLLMClient（DMKP_FAKE_LLM=1/true/yes）。"""
    return os.getenv("DMKP_FAKE_LLM", "").strip().lower() in ("1", "true", "yes")


def _effective_llm_config() -> Dict[str, str]:
    """合并环境变量与内存覆盖（内存覆盖优先，绝不落盘）。"""
    model_id = _llm_override.get("model_id") or os.getenv("LLM_MODEL_ID", "deepseek-v4-flash")
    base_url = _llm_override.get("base_url") or os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    api_key = _llm_override.get("api_key") or os.getenv("LLM_API_KEY", "")
    return {
        "model_id": model_id.strip(),
        "base_url": base_url.strip(),
        "api_key": api_key.strip(),
    }


def mask_api_key(key: str) -> str:
    """脱敏 API Key，绝不返回明文。"""
    if not key:
        return ""
    if len(key) <= 10:
        return "****"
    return f"{key[:3]}****{key[-3:]}"


def get_llm_settings() -> Dict[str, Any]:
    """返回公开的 LLM 配置摘要（永不包含明文 api_key）。"""
    with _llm_lock:
        cfg = _effective_llm_config()
    fake = is_fake_llm()
    has_key = bool(cfg["api_key"])
    return {
        "model_id": "fake-llm" if fake else cfg["model_id"],
        "base_url": cfg["base_url"],
        "has_key": has_key,
        "key_masked": mask_api_key(cfg["api_key"]),
        "fake": fake,
    }


def update_llm_settings(
    model_id: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """更新内存中的 LLM 配置覆盖并重置客户端缓存（不写磁盘）。

    参数为 None 时保持不变；传空字符串时清除对应覆盖项。
    """
    global _cached_client, _cached_signature
    with _llm_lock:
        for field, value in (
            ("model_id", model_id),
            ("base_url", base_url),
            ("api_key", api_key),
        ):
            if value is None:
                continue
            cleaned = value.strip()
            if cleaned:
                _llm_override[field] = cleaned
            else:
                _llm_override.pop(field, None)
        _cached_client = None
        _cached_signature = None
    return get_llm_settings()


def reset_client_cache() -> None:
    """清空客户端缓存（供测试或环境切换调用）。"""
    global _cached_client, _cached_signature
    with _llm_lock:
        _cached_client = None
        _cached_signature = None


def get_client() -> Any:
    """返回当前可用的 LLM 客户端。

    - 若 `DMKP_FAKE_LLM=1`，返回 `FakeLLMClient` 实例。
    - 否则返回按当前有效配置缓存的 `DeepSeekClient`。
    - 未配置 API Key 时抛 `RuntimeError`。
    """
    global _cached_client, _cached_signature
    with _llm_lock:
        fake = is_fake_llm()
        cfg = _effective_llm_config()
        sig = ("fake",) if fake else (cfg["model_id"], cfg["base_url"], cfg["api_key"])
        if _cached_client is not None and _cached_signature == sig:
            return _cached_client

        if fake:
            from trpg.fake_llm import FakeLLMClient

            _cached_client = FakeLLMClient()
            _cached_signature = sig
            return _cached_client

        if not cfg["api_key"]:
            raise RuntimeError("未配置 LLM_API_KEY，请在设置页填入 API Key 或启用 DMKP_FAKE_LLM=1。")

        _cached_client = DeepSeekClient(
            model_id=cfg["model_id"],
            base_url=cfg["base_url"],
            api_key=cfg["api_key"],
        )
        _cached_signature = sig
        return _cached_client


def require_client() -> Any:
    """路由层快捷依赖：获取 LLM 客户端，未配置时转为 HTTP 503。"""
    try:
        return get_client()
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


def is_llm_configured() -> bool:
    """当前是否具备可用的 LLM（含 Fake 模式）。"""
    if is_fake_llm():
        return True
    with _llm_lock:
        return bool(_effective_llm_config()["api_key"])


def build_wiki_agent(client: Any) -> Optional[WorldWikiAgent]:
    """根据给定 LLM 客户端创建 WorldWikiAgent；失败时返回 None。"""
    if client is None:
        return None
    try:
        return WorldWikiAgent(client)
    except Exception:
        return None


# -------------------- 会话并发锁 --------------------

_session_locks_guard = threading.Lock()
_session_locks: Dict[str, threading.Lock] = {}


def get_session_lock(session_id: str) -> threading.Lock:
    """获取指定会话的互斥锁（同一会话并发回合请求返回 409）。"""
    with _session_locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _session_locks[session_id] = lock
        return lock


def drop_session_lock(session_id: str) -> None:
    """删除会话后清理其锁引用。"""
    with _session_locks_guard:
        _session_locks.pop(session_id, None)


# -------------------- 隐私字段剥离 --------------------

_PRIVATE_STATE_FIELDS = ("secrets", "dm_outline", "turn_snapshots")


def strip_private_state(state: SessionState) -> Dict[str, Any]:
    """序列化公开会话状态，严格剥离 secrets、dm_outline、turn_snapshots 及反派幕后阴谋。"""
    data = state.model_dump()
    for field in _PRIVATE_STATE_FIELDS:
        data.pop(field, None)
    data["adversary_clocks"] = [c.to_public_dict() for c in (state.adversary_clocks or [])]
    data["has_wiki"] = state.wiki is not None
    data["wiki_page_count"] = len(state.wiki.pages) if state.wiki is not None else 0
    from trpg.interaction import roster
    data["audience"]=roster(state)
    data["can_undo"] = bool(getattr(state, "turn_snapshots", []))
    return data


def public_session_payload(state: SessionState) -> Dict[str, Any]:
    """构造 `{ state, messages }` 响应载荷（剥离私密字段）。"""
    return {
        "state": strip_private_state(state),
        "messages": [m.model_dump() for m in state.messages],
    }


def list_works_summary() -> List[Dict[str, Any]]:
    """返回写作工坊作品摘要列表（供开团向导导入 wiki 选择）。"""
    return get_work_store().list_works()


# -------------------- 实验性测试特性总开关 --------------------


def get_experimental_features() -> Dict[str, Any]:
    """返回当前生效的实验性测试特性总开关状态。"""
    from writing_assistant import is_global_pacer_enabled

    return {
        "phase_pacer_enabled": is_global_pacer_enabled(),
    }


def update_experimental_features(
    phase_pacer_enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    """更新内存中的实验性测试特性总开关（传 None 保持不变）。"""
    from writing_assistant import set_global_pacer_enabled

    if phase_pacer_enabled is not None:
        set_global_pacer_enabled(bool(phase_pacer_enabled))
    return get_experimental_features()
