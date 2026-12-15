"""Direct Feishu Open Platform API client (in-house app tenant_access_token, zero MCP required)."""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from .errors import PlainError

CANT_OPEN = "The app can’t open this link. Check that it’s a Feishu doc shared with the Maiya app."
RATE_LIMITED = {99991400, 99991663}
ACCESS_ERRORS = {1770002, 1770032, 1770003, 1770038, 131005, 131006, 91402, 91403, 99991672, 99991679}


def block_text(block: dict[str, Any] | None) -> str:
    if not isinstance(block, dict):
        return ""
    for val in block.values():
        if isinstance(val, dict) and isinstance(val.get("elements"), list):
            return "".join(
                (el.get("text_run") or {}).get("content", "")
                for el in val["elements"]
                if isinstance(el, dict)
            )
    return ""


class FeishuClient:
    def __init__(
        self,
        app_id: str,
        app_secret: str,
        base: str = "https://open.feishu.cn",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.base = base.rstrip("/")
        self.client = client or httpx.AsyncClient(timeout=30.0)
        self._token: dict[str, Any] | None = None

    async def tenant_token(self) -> str:
        if self._token and self._token["expires"] > time.time() + 120:
            return self._token["value"]
        r = await self.client.post(
            f"{self.base}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
        )
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if body.get("code") != 0:
            raise PlainError("The Feishu app could not sign in. Check its App ID and App Secret.", 502)
        self._token = {"value": body["tenant_access_token"], "expires": time.time() + float(body.get("expire", 7200))}
        return self._token["value"]

    async def sign_in(self) -> str:
        return await self.tenant_token()

    async def _api(
        self,
        method: str,
        path: str,
        query: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        qs = f"?{urlencode(query)}" if query else ""
        url = f"{self.base}{path}{qs}"
        for attempt in range(5):
            r = await self.client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {await self.tenant_token()}"},
                json=data,
            )
            try:
                body = r.json()
            except Exception:
                body = {"code": -1, "msg": f"Feishu returned no JSON ({r.status_code})"}
            if (r.status_code == 429 or body.get("code") in RATE_LIMITED) and attempt < 4:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if body.get("code") != 0:
                err = PlainError(f"Feishu: {body.get('msg', 'error')} ({body.get('code')})", 502)
                err.feishu_code = body.get("code")  # type: ignore[attr-defined]
                err.http_status = r.status_code  # type: ignore[attr-defined]
                raise err
            return body.get("data", {})
        raise PlainError("Feishu isn’t answering right now. Try again in a minute.", 503)

    @staticmethod
    def _token_of(url: str) -> tuple[str, str]:
        m = re.search(r"/(docx|wiki)/([A-Za-z0-9_]+)", str(url))
        if not m:
            raise PlainError(CANT_OPEN, 400)
        return m.group(1), m.group(2)

    async def document(self, url: str) -> dict[str, str]:
        try:
            kind, doc_id = self._token_of(url)
            if kind == "wiki":
                node = (await self._api("GET", "/open-apis/wiki/v2/spaces/get_node", {"token": doc_id})).get("node", {})
                if node.get("obj_type") != "docx":
                    raise PlainError("This wiki page is not a Feishu doc.", 400)
                doc_id = node["obj_token"]
            doc = (await self._api("GET", f"/open-apis/docx/v1/documents/{doc_id}")).get("document", {})
            return {"document_id": doc_id, "title": doc.get("title", ""), "source_url": url}
        except PlainError as err:
            fc = getattr(err, "feishu_code", None)
            hs = getattr(err, "http_status", None)
            if fc in ACCESS_ERRORS or hs in (403, 404):
                raise PlainError(CANT_OPEN, 404) from err
            if fc is not None:
                raise PlainError("Feishu isn’t answering right now. Try again in a minute.", 503) from err
            raise
        except httpx.HTTPError as err:
            raise PlainError("Feishu isn’t answering right now. Try again in a minute.", 503) from err

    async def blocks(self, doc_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = ""
        while True:
            q: dict[str, Any] = {"page_size": 500, "document_revision_id": -1}
            if page:
                q["page_token"] = page
            d = await self._api("GET", f"/open-apis/docx/v1/documents/{doc_id}/blocks", q)
            out.extend(d.get("items", []))
            page = d.get("page_token", "") if d.get("has_more") else ""
            if not page:
                break
        return out

    async def update(self, doc_id: str, writes: list[dict[str, Any]], key: str) -> None:
        for i in range(0, len(writes), 100):
            part = writes[i : i + 100]
            h = hashlib.sha256(f"{key}:{','.join(w['block_id'] for w in part)}".encode("utf-8")).hexdigest()
            client_token = f"{h[:8]}-{h[8:12]}-4{h[13:16]}-a{h[17:20]}-{h[20:32]}"
            await self._api(
                "PATCH",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks/batch_update",
                {"document_revision_id": -1, "client_token": client_token},
                {
                    "requests": [
                        {"block_id": w["block_id"], "update_text_elements": {"elements": w["elements"]}}
                        for w in part
                    ]
                },
            )

    async def can_edit(self, doc_id: str) -> bool:
        d = await self._api(
            "GET",
            f"/open-apis/drive/v1/permissions/{quote(doc_id, safe='')}/members/auth",
            {"type": "docx", "action": "edit"},
        )
        return d.get("auth_result") is True
