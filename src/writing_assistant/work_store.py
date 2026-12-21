"""作品repo：多作品持续化维护的持久层。

目录布局（data/works/）：
  index.json              注册表（作品清单 + 当前激活 id）
  <work_id>/document.txt    文档正文（单一事实来源）
  <work_id>/memory.json     DocumentMemory（不含 wiki 正文）
  <work_id>/wiki/           世界wiki Markdown 文档集合
  <work_id>/snapshots/      文档版本快照（自动快照只保留最新一份；手动快照不限量）+ .meta.json 节流状态

运行期间以 session 内存为事实来源；启动/切换作品时以文件为准重建。
"""

import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .memory import DocumentMemory
from .world_wiki import WorldWiki


class WorkStore:
    """作品库存储：注册表管理、作品 CRUD、文档快照与节流。

    快照策略：自动快照（auto）只保留最新一份；手动/其他原因快照不限量，由用户自行删除。
    """

    SNAPSHOT_MIN_DELTA_CHARS = 500        # 文档变化超 500 字才自动快照
    SNAPSHOT_MIN_INTERVAL_SEC = 1800      # 距上次快照超 30 分钟才自动快照
    AUTO_REASON = "auto"                  # 自动快照原因标识（用于文件名与保留策略）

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
        return {"works": [], "active_id": ""}

    def _write_index(self, data: Dict[str, Any]) -> None:
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._index_path)

    def list_works(self) -> List[Dict[str, Any]]:
        """返回注册表中的作品清单。"""
        return list(self._read_index().get("works", []))

    def active_id(self) -> str:
        """当前激活作品 id（可为空串）。"""
        return self._read_index().get("active_id", "")

    def set_active(self, work_id: str) -> None:
        """设置激活作品。"""
        idx = self._read_index()
        idx["active_id"] = work_id
        self._write_index(idx)

    def _touch(self, work_id: str) -> None:
        idx = self._read_index()
        for w in idx.get("works", []):
            if w.get("id") == work_id:
                w["updated_at"] = datetime.now().isoformat()
        self._write_index(idx)

    # ------------------------------------------------------------------ #
    #  作品 CRUD
    # ------------------------------------------------------------------ #
    _ID_ILLEGAL = re.compile(r"[^\w一-龥-]+")

    def _unique_id(self, title: str) -> str:
        slug = self._ID_ILLEGAL.sub("_", title.strip()).strip("_") or "未命名"
        slug = slug[:20]
        base = f"w_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{slug}"
        work_id, n = base, 1
        while (self.root / work_id).exists():
            n += 1
            work_id = f"{base}_{n}"
        return work_id

    def work_dir(self, work_id: str) -> Path:
        return self.root / work_id

    def create_work(self, title: str) -> str:
        """新建作品（空文档+空记忆），置为激活，返回 work_id。"""
        work_id = self._unique_id(title)
        work_dir = self.work_dir(work_id)
        (work_dir / "snapshots").mkdir(parents=True, exist_ok=True)
        memory = DocumentMemory()
        memory.metadata["title"] = title
        self.save_work(work_id, memory)

        idx = self._read_index()
        now = datetime.now().isoformat()
        idx.setdefault("works", []).append(
            {"id": work_id, "title": title, "created_at": now, "updated_at": now}
        )
        idx["active_id"] = work_id
        self._write_index(idx)
        return work_id

    def load_work(self, work_id: str) -> Tuple[str, DocumentMemory]:
        """加载作品：document.txt 为正文事实来源；wiki 优先 wiki/ 目录，
        无目录但 memory.json 内嵌旧数据时自动拆出迁移。"""
        work_dir = self.work_dir(work_id)
        memory = DocumentMemory()
        mem_path = work_dir / "memory.json"
        if mem_path.exists():
            try:
                memory = DocumentMemory.load(mem_path)
            except Exception:
                memory = DocumentMemory()

        wiki_dir = work_dir / "wiki"
        if wiki_dir.is_dir():
            memory.world_wiki = WorldWiki.from_directory(wiki_dir)
        elif memory.world_wiki is not None:
            # 迁移：旧版内嵌 wiki 拆出为 Markdown 目录
            memory.world_wiki.to_directory(wiki_dir)

        doc_path = work_dir / "document.txt"
        document_text = doc_path.read_text(encoding="utf-8") if doc_path.exists() else memory.document_text
        memory.document_text = document_text
        return document_text, memory

    def save_work(self, work_id: str, memory: DocumentMemory) -> None:
        """保存作品：document.txt + memory.json（不含 wiki）+ wiki/ 目录（若有 wiki）。"""
        work_dir = self.work_dir(work_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "document.txt").write_text(memory.document_text, encoding="utf-8")
        tmp = work_dir / "memory.tmp"
        tmp.write_text(
            json.dumps(memory.to_dict(exclude_wiki=True), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(work_dir / "memory.json")
        if memory.world_wiki is not None:
            memory.world_wiki.to_directory(work_dir / "wiki")
        if any(w.get("id") == work_id for w in self.list_works()):
            self._touch(work_id)

    def rename_work(self, work_id: str, title: str) -> None:
        """重命名作品（注册表标题）。"""
        idx = self._read_index()
        for w in idx.get("works", []):
            if w.get("id") == work_id:
                w["title"] = title
                w["updated_at"] = datetime.now().isoformat()
        self._write_index(idx)

    def delete_work(self, work_id: str) -> None:
        """删除作品目录与注册表项；激活指针移交给剩余第一个作品（无则置空）。"""
        work_dir = self.work_dir(work_id)
        if work_dir.is_dir():
            shutil.rmtree(work_dir)
        idx = self._read_index()
        idx["works"] = [w for w in idx.get("works", []) if w.get("id") != work_id]
        if idx.get("active_id") == work_id:
            idx["active_id"] = idx["works"][0]["id"] if idx["works"] else ""
        self._write_index(idx)

    # ------------------------------------------------------------------ #
    #  快照
    # ------------------------------------------------------------------ #
    @property
    def _snap_meta_name(self) -> str:
        return ".meta.json"

    def _snap_dir(self, work_id: str) -> Path:
        d = self.work_dir(work_id) / "snapshots"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _read_snap_meta(self, work_id: str) -> Dict[str, Any]:
        meta_path = self._snap_dir(work_id) / self._snap_meta_name
        if meta_path.exists():
            try:
                return json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"last_len": 0, "last_time": 0}

    def should_snapshot(self, work_id: str, current_text: str) -> bool:
        """节流判定：文档长度变化超阈值，或距上次快照超间隔。"""
        if not current_text.strip():
            return False
        meta = self._read_snap_meta(work_id)
        if abs(len(current_text) - int(meta.get("last_len", 0))) > self.SNAPSHOT_MIN_DELTA_CHARS:
            return True
        return (time.time() - float(meta.get("last_time", 0))) > self.SNAPSHOT_MIN_INTERVAL_SEC

    def snapshot(self, work_id: str, reason: str = "manual") -> str:
        """把当前 document.txt 存为快照，返回快照文件名。

        自动快照（reason=auto）只保留最新一份（写入后删除旧的自动快照）；
        其余原因的快照不限量保留。
        """
        work_dir = self.work_dir(work_id)
        doc_path = work_dir / "document.txt"
        snap_dir = self._snap_dir(work_id)
        reason_slug = WorldWiki._sanitize_filename(reason, max_len=20)
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{reason_slug}.txt"
        text = doc_path.read_text(encoding="utf-8") if doc_path.exists() else ""
        (snap_dir / name).write_text(text, encoding="utf-8")

        (snap_dir / self._snap_meta_name).write_text(
            json.dumps({"last_len": len(text), "last_time": time.time()}),
            encoding="utf-8",
        )

        if reason == self.AUTO_REASON:
            # 自动快照只保留最新一份
            for old in self.list_snapshots(work_id):
                if old != name and old.endswith(f"_{self.AUTO_REASON}.txt"):
                    (snap_dir / old).unlink(missing_ok=True)
        return name

    def list_snapshots(self, work_id: str) -> List[str]:
        """返回快照文件名列表（新→旧）。"""
        snap_dir = self._snap_dir(work_id)
        names = [p.name for p in snap_dir.glob("*.txt")]
        return sorted(names, reverse=True)

    def restore_snapshot(self, work_id: str, name: str) -> Optional[str]:
        """读取快照内容（不改动当前文档，由调用方决定如何应用）。"""
        snap_path = self._snap_dir(work_id) / name
        if not snap_path.exists():
            return None
        return snap_path.read_text(encoding="utf-8")

    def delete_snapshot(self, work_id: str, name: str) -> bool:
        """删除指定快照（仅限 snapshots 目录内的 .txt 文件），返回是否删除成功。"""
        snap_path = self._snap_dir(work_id) / name
        if snap_path.name != name or snap_path.suffix != ".txt" or not snap_path.exists():
            return False
        snap_path.unlink()
        return True
