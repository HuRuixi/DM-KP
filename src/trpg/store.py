"""TRPG 会话持久化：data/trpg/sessions/<id>/{session.json, messages.jsonl, wiki/}。"""

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from writing_assistant import WorldWiki

from .models import ChatMessage, SessionState


class TRPGStore:
    """TRPG 会话库（注册表 + 每会话一目录）。"""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ #
    #  注册表
    # ------------------------------------------------------------------ #
    @property
    def _index_path(self) -> Path:
        return self.root / "index.json"

    def _read_index(self) -> Dict[str, Any]:
        if self._index_path.exists():
            try:
                return json.loads(self._index_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"sessions": [], "active_id": ""}

    def _write_index(self, data: Dict[str, Any]) -> None:
        self._index_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list_sessions(self) -> List[Dict[str, Any]]:
        """返回注册表中的会话清单。"""
        return list(self._read_index().get("sessions", []))

    def active_id(self) -> str:
        """当前激活会话 id（可为空串）。"""
        return self._read_index().get("active_id", "")

    def set_active(self, session_id: str) -> None:
        """设置激活会话。"""
        idx = self._read_index()
        idx["active_id"] = session_id
        self._write_index(idx)

    # ------------------------------------------------------------------ #
    #  会话 CRUD
    # ------------------------------------------------------------------ #
    def _unique_id(self, title: str) -> str:
        slug = re.sub(r"[^\w一-龥-]+", "_", title.strip()).strip("_")[:16] or "冒险"
        base = f"s_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{slug}"
        session_id, n = base, 1
        while (self.root / session_id).exists():
            n += 1
            session_id = f"{base}_{n}"
        return session_id

    def session_dir(self, session_id: str) -> Path:
        return self.root / session_id

    def create_session(self, state: SessionState) -> str:
        """登记并保存新会话，置为激活，返回 session_id。"""
        session_id = self._unique_id(state.title)
        state.session_id = session_id
        self.save_session(state)
        idx = self._read_index()
        now = datetime.now().isoformat()
        idx.setdefault("sessions", []).append(
            {"id": session_id, "title": state.title, "mode": state.mode,
             "created_at": now, "updated_at": now}
        )
        idx["active_id"] = session_id
        self._write_index(idx)
        return session_id

    def save_session(self, state: SessionState) -> None:
        """保存会话：session.json + messages.jsonl + wiki/ 目录（若有 wiki）。"""
        from .asset_identity import sync_actor_names
        sync_actor_names(state)
        from .gear import project_gear
        from .operations import sync_work
        project_gear(state)
        sync_work(state)
        d = self.session_dir(state.session_id)
        d.mkdir(parents=True, exist_ok=True)
        # Wiki 另存；撤销到首次创建之前时，不重新读回旧目录。
        payload=state.model_dump(mode="json")
        payload["_has_session_wiki"]=state.wiki is not None
        (d / "session.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2), encoding="utf-8")
        with (d / "messages.jsonl").open("w", encoding="utf-8") as f:
            for msg in state.messages:
                f.write(msg.model_dump_json() + "\n")
        if state.wiki is not None:
            state.wiki.to_directory(d / "wiki")
        idx = self._read_index()
        for s in idx.get("sessions", []):
            if s.get("id") == state.session_id:
                s["updated_at"] = datetime.now().isoformat()
                s["title"] = state.title
        self._write_index(idx)

    def load_session(self, session_id: str) -> Optional[SessionState]:
        """加载会话；不存在或损坏返回 None。"""
        d = self.session_dir(session_id)
        if not (d / "session.json").exists():
            return None
        try:
            payload=json.loads((d / "session.json").read_text(encoding="utf-8"))
            has_wiki=payload.pop("_has_session_wiki",True)
            state=SessionState(**payload)
        except Exception:
            return None
        msg_path = d / "messages.jsonl"
        if msg_path.exists():
            for line in msg_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    state.messages.append(ChatMessage(**json.loads(line)))
                except Exception:
                    continue
        wiki_dir = d / "wiki"
        if has_wiki and wiki_dir.is_dir():
            state.wiki = WorldWiki.from_directory(wiki_dir)
        return state

    def rename_session(self, session_id: str, title: str) -> None:
        """重命名会话。"""
        idx = self._read_index()
        for s in idx.get("sessions", []):
            if s.get("id") == session_id:
                s["title"] = title
                s["updated_at"] = datetime.now().isoformat()
        self._write_index(idx)

    def delete_session(self, session_id: str) -> None:
        """删除会话目录与注册表项；激活指针移交给剩余第一个会话（无则置空）。"""
        d = self.session_dir(session_id)
        if d.is_dir():
            shutil.rmtree(d)
        idx = self._read_index()
        idx["sessions"] = [s for s in idx.get("sessions", []) if s.get("id") != session_id]
        if idx.get("active_id") == session_id:
            idx["active_id"] = idx["sessions"][0]["id"] if idx["sessions"] else ""
        self._write_index(idx)
