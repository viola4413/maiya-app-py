"""Google Cloud clients: Service Account Metadata token, Firestore, Shared Drive (team-scoped), and OAuth 2.0."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import time
import uuid
from typing import Any, Callable, Awaitable
from urllib.parse import quote, urlencode

import httpx

from .errors import PlainError

FOLDER_MIME = "application/vnd.google-apps.folder"


def make_service_token(client: httpx.AsyncClient | None = None) -> Callable[[], Awaitable[str]]:
    cached: dict[str, Any] = {}

    async def get_token() -> str:
        env_tok = os.environ.get("GOOGLE_ACCESS_TOKEN", "").strip()
        if env_tok:
            return env_tok
        if cached.get("value") and cached.get("expires", 0) > time.time() + 60:
            return cached["value"]
        own_client = client is None
        c = httpx.AsyncClient(timeout=15.0) if own_client else client
        try:
            r = await c.get(
                "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                headers={"Metadata-Flavor": "Google"},
            )
            if r.status_code != 200:
                raise PlainError("The server could not get its Google access token.", 500)
            body = r.json()
            cached["value"] = body["access_token"]
            cached["expires"] = time.time() + float(body["expires_in"])
            return cached["value"]
        finally:
            if own_client:
                await c.aclose()

    return get_token


async def _gcall(
    client: httpx.AsyncClient,
    token_fn: Callable[[], Awaitable[str]],
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    content: bytes | str | None = None,
    ok_missing: bool = False,
    retries: int = 3,
) -> httpx.Response | None:
    for attempt in range(retries + 1):
        hdrs = {"Authorization": f"Bearer {await token_fn()}", **(headers or {})}
        r = await client.request(method, url, headers=hdrs, content=content)
        if ok_missing and r.status_code == 404:
            return None
        if (r.status_code == 429 or r.status_code >= 500) and attempt < retries:
            await asyncio.sleep(0.8 * (attempt + 1))
            continue
        if r.status_code < 200 or r.status_code >= 300:
            raise PlainError(f"Google {method} failed ({r.status_code}): {r.text[:200]}", 502)
        return r
    return None


def _enc(v: Any) -> dict[str, Any]:
    if v is None:
        return {"nullValue": None}
    if isinstance(v, bool):
        return {"booleanValue": v}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, str):
        return {"stringValue": v}
    if isinstance(v, list):
        return {"arrayValue": {"values": [_enc(x) for x in v]}}
    if isinstance(v, dict):
        return {"mapValue": {"fields": {k: _enc(x) for k, x in v.items() if x is not None}}}
    return {"stringValue": str(v)}


def _dec(v: dict[str, Any]) -> Any:
    if "nullValue" in v:
        return None
    if "booleanValue" in v:
        return v["booleanValue"]
    if "integerValue" in v:
        return int(v["integerValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "stringValue" in v:
        return v["stringValue"]
    if "timestampValue" in v:
        return v["timestampValue"]
    if "arrayValue" in v:
        return [_dec(x) for x in v["arrayValue"].get("values", [])]
    if "mapValue" in v:
        return _dec_fields(v["mapValue"].get("fields"))
    return None


def _dec_fields(f: dict[str, Any] | None) -> dict[str, Any]:
    return {k: _dec(v) for k, v in (f or {}).items()}


class FirestoreStore:
    def __init__(
        self,
        project: str,
        token_fn: Callable[[], Awaitable[str]],
        database: str = "(default)",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/{database}/documents"
        self.token_fn = token_fn
        self.client = client or httpx.AsyncClient(timeout=30.0)

    def _url(self, col: str, doc_id: str) -> str:
        return f"{self.base}/{col}/{quote(doc_id, safe='')}"

    async def get(self, col: str, doc_id: str) -> dict[str, Any] | None:
        r = await _gcall(self.client, self.token_fn, "GET", self._url(col, doc_id), ok_missing=True)
        return _dec_fields(r.json().get("fields")) if r else None

    async def set(self, col: str, doc_id: str, value: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps({"fields": _enc(value)["mapValue"]["fields"]})
        r = await _gcall(
            self.client,
            self.token_fn,
            "PATCH",
            self._url(col, doc_id),
            headers={"Content-Type": "application/json"},
            content=payload,
        )
        return _dec_fields(r.json().get("fields")) if r else {}

    async def update(self, col: str, doc_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        mask = "&".join(f"updateMask.fieldPaths={quote(k, safe='')}" for k in patch.keys())
        payload = json.dumps({"fields": _enc(patch)["mapValue"]["fields"]})
        r = await _gcall(
            self.client,
            self.token_fn,
            "PATCH",
            f"{self._url(col, doc_id)}?{mask}",
            headers={"Content-Type": "application/json"},
            content=payload,
        )
        return _dec_fields(r.json().get("fields")) if r else {}

    async def list(self, col: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = ""
        while True:
            qs = f"?pageSize=300{('&pageToken=' + quote(page, safe='')) if page else ''}"
            r = await _gcall(self.client, self.token_fn, "GET", f"{self.base}/{col}{qs}")
            body = r.json() if r else {}
            for doc in body.get("documents", []):
                doc_id = doc["name"].split("/")[-1]
                out.append({"id": doc_id, **_dec_fields(doc.get("fields"))})
            page = body.get("nextPageToken", "")
            if not page:
                break
        return out

    async def add(self, col: str, value: dict[str, Any]) -> str:
        doc_id = str(uuid.uuid4())
        await self.set(col, doc_id, value)
        return doc_id

    async def remove(self, col: str, doc_id: str) -> None:
        await _gcall(self.client, self.token_fn, "DELETE", self._url(col, doc_id), ok_missing=True)


def _q(s: str) -> str:
    escaped = str(s).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _safe_name(text: str) -> str:
    return re.sub(r"[\\/]", "_", text)


class DriveFiles:
    """Shared Drive file manager supporting team-scoped folder isolation.

    Layout inside Maiya Records (root Shared Drive folder):
      - When project has team_id: Group_<team_id>/<title> · <jobId>/<file>
      - Otherwise:                <title> · <jobId>/<file>
    """

    def __init__(
        self,
        root_folder_id: str,
        token_fn: Callable[[], Awaitable[str]],
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.root = root_folder_id
        self.token_fn = token_fn
        self.client = client or httpx.AsyncClient(timeout=45.0)
        self.ids: dict[str, str] = {}

    async def check(self) -> dict[str, Any]:
        url = (
            f"https://www.googleapis.com/drive/v3/files/{quote(self.root, safe='')}"
            "?supportsAllDrives=true&fields=id,name,driveId,trashed,capabilities(canAddChildren)"
        )
        r = await _gcall(self.client, self.token_fn, "GET", url, ok_missing=True, retries=0)
        if not r:
            return {
                "ok": False,
                "detail": "Maiya can’t find the Drive folder set in DRIVE_FOLDER_ID.",
                "fix": "Check DRIVE_FOLDER_ID, and add the Maiya service account to the shared drive as Content manager.",
            }
        f = r.json()
        name = f"“{f.get('name', '')}”"
        if f.get("trashed"):
            return {"ok": False, "detail": f"The folder {name} is in the bin.", "fix": "Restore it in Drive or update DRIVE_FOLDER_ID."}
        if not f.get("driveId"):
            return {
                "ok": False,
                "detail": f"The folder {name} is in someone’s My Drive, not a shared drive.",
                "fix": "Use a folder in the company shared drive. The Maiya service account can’t save files in My Drive.",
            }
        if not (f.get("capabilities") or {}).get("canAddChildren"):
            return {
                "ok": False,
                "detail": f"Maiya can see {name} but can’t add files to it.",
                "fix": "Make the Maiya service account a Content manager of the shared drive.",
            }
        return {"ok": True, "detail": f"Can save files into {name} in the shared drive."}

    async def find(self, parent: str, name: str, folder: bool = False) -> str | None:
        query = f"{_q(parent)} in parents and name = {_q(name)} and trashed = false"
        if folder:
            query += f" and mimeType = '{FOLDER_MIME}'"
        url = (
            "https://www.googleapis.com/drive/v3/files?supportsAllDrives=true&includeItemsFromAllDrives=true"
            f"&corpora=allDrives&orderBy=modifiedTime%20desc&fields=files(id,name)&q={quote(query, safe='')}"
        )
        r = await _gcall(self.client, self.token_fn, "GET", url)
        files = (r.json() if r else {}).get("files", [])
        return files[0]["id"] if files else None

    async def folder(self, parent: str, name: str) -> str:
        key = f"{parent}/{name}"
        if key in self.ids:
            return self.ids[key]
        fid = await self.find(parent, name, folder=True)
        if not fid:
            r = await _gcall(
                self.client,
                self.token_fn,
                "POST",
                "https://www.googleapis.com/drive/v3/files?supportsAllDrives=true",
                headers={"Content-Type": "application/json"},
                content=json.dumps({"name": name, "mimeType": FOLDER_MIME, "parents": [parent]}),
                retries=0,
            )
            fid = r.json()["id"] if r else ""
        self.ids[key] = fid
        return fid

    async def _project_parent(self, project: dict[str, Any]) -> str:
        parent = self.root
        team_id = project.get("team_id") or project.get("teamId")
        if team_id:
            parent = await self.folder(parent, _safe_name(f"Group_{team_id}"))
        proj_name = _safe_name(f"{project['title']} · {project['jobId']}")
        return await self.folder(parent, proj_name)

    async def place(self, project: dict[str, Any], name: str) -> tuple[str, str]:
        parts = name.split("/")
        filename = parts.pop()
        parent = await self._project_parent(project)
        for p in parts:
            parent = await self.folder(parent, p)
        return parent, filename

    async def file_id(self, project: dict[str, Any], name: str) -> str | None:
        key = f"{project['jobId']}:{name}"
        if key in self.ids:
            return self.ids[key]
        parent, filename = await self.place(project, name)
        fid = await self.find(parent, filename)
        if fid:
            self.ids[key] = fid
        return fid

    async def read(self, project: dict[str, Any], name: str) -> str:
        fid = await self.file_id(project, name)
        if not fid:
            raise PlainError(f"Missing file in the records folder: {name}", 404)
        r = await _gcall(
            self.client,
            self.token_fn,
            "GET",
            f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=true",
        )
        return r.text if r else ""

    async def write(self, project: dict[str, Any], name: str, content: str, mime: str = "application/json") -> None:
        fid = await self.file_id(project, name)
        if fid:
            await _gcall(
                self.client,
                self.token_fn,
                "PATCH",
                f"https://www.googleapis.com/upload/drive/v3/files/{fid}?uploadType=media&supportsAllDrives=true",
                headers={"Content-Type": mime},
                content=content.encode("utf-8"),
            )
            return
        parent, filename = await self.place(project, name)
        boundary = f"maiya{uuid.uuid4().hex}"
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps({'name': filename, 'parents': [parent]})}\r\n"
            f"--{boundary}\r\nContent-Type: {mime}; charset=UTF-8\r\n\r\n"
            f"{content}\r\n--{boundary}--"
        )
        r = await _gcall(
            self.client,
            self.token_fn,
            "POST",
            "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true",
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            content=body.encode("utf-8"),
            retries=0,
        )
        new_id = r.json()["id"] if r else ""
        self.ids[f"{project['jobId']}:{name}"] = new_id

    async def grant_viewer(self, folder_id: str, email: str) -> None:
        """Grant read-only Viewer access on a team/project subfolder (human users never get write)."""
        await _gcall(
            self.client,
            self.token_fn,
            "POST",
            f"https://www.googleapis.com/drive/v3/files/{quote(folder_id, safe='')}/permissions?supportsAllDrives=true&sendNotificationEmail=false",
            headers={"Content-Type": "application/json"},
            content=json.dumps({"role": "reader", "type": "user", "emailAddress": email}),
        )

    async def trash_folder(self, project: dict[str, Any]) -> bool:
        parent = self.root
        team_id = project.get("team_id") or project.get("teamId")
        if team_id:
            team_fid = await self.find(parent, _safe_name(f"Group_{team_id}"), folder=True)
            if not team_fid:
                return False
            parent = team_fid
        fid = await self.find(parent, _safe_name(f"{project['title']} · {project['jobId']}"), folder=True)
        if not fid:
            return False
        await _gcall(
            self.client,
            self.token_fn,
            "PATCH",
            f"https://www.googleapis.com/drive/v3/files/{fid}?supportsAllDrives=true",
            headers={"Content-Type": "application/json"},
            content=json.dumps({"trashed": True}),
        )
        self.ids.clear()
        return True


class GoogleOAuth:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        base_url: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.main_redirect = f"{base_url}/auth/callback"
        self.client = client or httpx.AsyncClient(timeout=20.0)

    def login_url(self, state: str, redirect: str | None = None) -> str:
        params = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect or self.main_redirect,
                "response_type": "code",
                "scope": "openid email profile https://www.googleapis.com/auth/cloud-platform",
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{params}"

    async def exchange(self, code: str, redirect: str | None = None) -> dict[str, Any]:
        r = await self.client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect or self.main_redirect,
                "grant_type": "authorization_code",
            },
        )
        if r.status_code != 200:
            raise PlainError("Google sign-in did not finish. Try again.", 400)
        t = r.json()
        payload_b64 = t["id_token"].split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64))
        if not claims.get("email_verified"):
            raise PlainError("This Google account’s email is not verified.", 403)
        return {
            "email": claims["email"].lower(),
            "name": claims.get("name", ""),
            "refresh": t.get("refresh_token"),
            "access": t["access_token"],
            "expires": time.time() + float(t["expires_in"]),
        }

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        r = await self.client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
            },
        )
        if r.status_code != 200:
            raise PlainError("Your Google sign-in has expired. Sign out and sign in again.", 403)
        t = r.json()
        return {"access": t["access_token"], "expires": time.time() + float(t["expires_in"])}
