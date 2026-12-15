"""Local stand-in implementations for zero-network local development and pytest."""
from __future__ import annotations

import copy
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from .errors import PlainError


class MemoryStore:
    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict[str, Any]]] = {}

    def _col(self, name: str) -> dict[str, dict[str, Any]]:
        return self.data.setdefault(name, {})

    async def get(self, col: str, doc_id: str) -> dict[str, Any] | None:
        val = self._col(col).get(doc_id)
        return copy.deepcopy(val) if val is not None else None

    async def set(self, col: str, doc_id: str, value: dict[str, Any]) -> dict[str, Any]:
        self._col(col)[doc_id] = copy.deepcopy(value)
        return copy.deepcopy(value)

    async def update(self, col: str, doc_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        merged = {**self._col(col).get(doc_id, {}), **copy.deepcopy(patch)}
        self._col(col)[doc_id] = merged
        return copy.deepcopy(merged)

    async def list(self, col: str) -> list[dict[str, Any]]:
        return [{"id": k, **copy.deepcopy(v)} for k, v in self._col(col).items()]

    async def add(self, col: str, value: dict[str, Any]) -> str:
        doc_id = str(uuid.uuid4())
        await self.set(col, doc_id, value)
        return doc_id

    async def remove(self, col: str, doc_id: str) -> None:
        self._col(col).pop(doc_id, None)


class LocalFiles:
    """Simulates Google Shared Drive including team-scoped subfolder layout."""

    def __init__(self, base_dir: Path | str) -> None:
        self.dir = Path(base_dir)
        self.viewer_grants: list[tuple[str, str]] = []

    def _folder(self, project: dict[str, Any]) -> Path:
        safe = lambda s: re.sub(r'[\\/:*?"<>|]', "_", str(s))
        team_id = project.get("team_id") or project.get("teamId")
        base = self.dir / f"Group_{safe(team_id)}" if team_id else self.dir
        return base / safe(f"{project['title']} · {project['jobId']}")

    async def check(self) -> dict[str, Any]:
        return {"ok": True, "detail": "Can save files into the local Shared Drive stand-in (team-scoped folder ready)."}

    async def read(self, project: dict[str, Any], name: str) -> str:
        return (self._folder(project) / Path(*name.split("/"))).read_text("utf-8")

    async def write(self, project: dict[str, Any], name: str, content: str, mime: str = "application/json") -> None:
        target = self._folder(project) / Path(*name.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, "utf-8")

    async def grant_viewer(self, folder_id: str, email: str) -> None:
        self.viewer_grants.append((folder_id, email))

    async def trash_folder(self, project: dict[str, Any]) -> bool:
        d = self._folder(project)
        if not d.exists():
            return False
        shutil.rmtree(d, ignore_errors=True)
        return True


class FakeFeishu:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.writes = 0

    def add_document(self, doc_id: str, title: str, lines: list[str]) -> str:
        blocks: list[dict[str, Any]] = [
            {
                "block_id": doc_id,
                "block_type": 1,
                "page": {"elements": [{"text_run": {"content": title}}]},
                "children": [f"{doc_id}_{i}" for i in range(len(lines))],
            }
        ]
        for i, line in enumerate(lines):
            blocks.append(
                {
                    "block_id": f"{doc_id}_{i}",
                    "block_type": 2,
                    "parent_id": doc_id,
                    "text": {"elements": [{"text_run": {"content": line}}]},
                }
            )
        self.docs[doc_id] = {"title": title, "blocks": blocks}
        return f"https://local.feishu.cn/docx/{doc_id}"

    async def sign_in(self) -> str:
        return "local-tenant-token"

    async def document(self, url: str) -> dict[str, str]:
        m = re.search(r"/docx/([A-Za-z0-9_]+)", str(url))
        doc_id = m.group(1) if m else ""
        if doc_id not in self.docs:
            raise PlainError("The app can’t open this link. Check that it’s a Feishu doc shared with the app.", 404)
        return {"document_id": doc_id, "title": self.docs[doc_id]["title"], "source_url": url}

    async def blocks(self, doc_id: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self.docs[doc_id]["blocks"])

    async def update(self, doc_id: str, writes: list[dict[str, Any]], key: str = "") -> None:
        d = self.docs[doc_id]
        for w in writes:
            for b in d["blocks"]:
                if b["block_id"] == w["block_id"]:
                    b["text"]["elements"] = copy.deepcopy(w["elements"])
                    self.writes += 1
                    break

    async def can_edit(self, doc_id: str) -> bool:
        return doc_id in self.docs


class FakeAgents:
    def set_token_source(self, fn: Any) -> None:
        pass

    async def check(self, email: str) -> dict[str, dict[str, Any]]:
        return {
            role: {
                "ok": True,
                "detail": f"Answered (stand-in as {email}, stateless GE session verified).",
                "session": f"projects/local/locations/global/collections/default_collection/engines/local/sessions/{role}-1",
            }
            for role in ("reader", "localizer", "editor")
        }
