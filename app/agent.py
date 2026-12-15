"""Gemini Enterprise Discovery Engine streamAssist client (per-user OAuth token + stateless session support)."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Awaitable

import httpx

from .errors import PlainError


def read_google_answer(body: Any, engine_suffix: str) -> dict[str, str]:
    events = body if isinstance(body, list) else [body]
    words: list[str] = []
    session = ""
    state = ""
    for event in events:
        if not isinstance(event, dict) or event.get("error") or event.get("connectorAuthErrors"):
            raise PlainError("Gemini Enterprise reported a service or access error.", 502)
        answer = event.get("answer") or {}
        for reply in answer.get("replies") or []:
            content = (reply.get("groundedContent") or {}).get("content") or {}
            if not content.get("thought") and content.get("role") != "user" and isinstance(content.get("text"), str):
                words.append(content["text"])
        if answer.get("state"):
            state = answer["state"]
        sess = (event.get("sessionInfo") or {}).get("session")
        if not sess and isinstance(answer.get("name"), str) and "/assistAnswers/" in answer["name"]:
            sess = answer["name"].split("/assistAnswers/")[0]
        if sess:
            session = sess
    if state != "SUCCEEDED" or not session.strip() or f"{engine_suffix}/sessions/" not in session:
        raise PlainError("Gemini Enterprise did not confirm the answer was complete.", 502)
    # Strip leading whitespace heartbeat chunks that Discovery Engine streamAssist can emit
    return {"session": session, "text": "".join(words).strip()}


class GEAgentsClient:
    def __init__(
        self,
        project: str,
        app_id: str,
        agent_ids: dict[str, str],
        location: str = "global",
        token_for: Callable[[str], Awaitable[str]] | None = None,
        client: httpx.AsyncClient | None = None,
        retry_delay_s: float = 5.0,
    ) -> None:
        self.agent_ids = agent_ids
        self._token_for = token_for
        self.client = client or httpx.AsyncClient(timeout=120.0)
        self.retry_delay_s = retry_delay_s
        self.engine_suffix = f"/locations/{location}/collections/default_collection/engines/{app_id}"
        host = "discoveryengine.googleapis.com" if location == "global" else f"{location}-discoveryengine.googleapis.com"
        self.url = f"https://{host}/v1/projects/{project}{self.engine_suffix}/assistants/default_assistant:streamAssist"

    def set_token_source(self, fn: Callable[[str], Awaitable[str]]) -> None:
        self._token_for = fn

    async def send(
        self,
        role: str,
        access_token: str,
        text: str,
        timeout_s: float = 90.0,
        session: str | None = None,
    ) -> dict[str, str]:
        agent_id = self.agent_ids.get(role)
        if not agent_id:
            raise PlainError(f"No Gemini Enterprise agent is set for the {role}.", 400)
        payload: dict[str, Any] = {
            "query": {"text": text},
            "agentsSpec": {"agentSpecs": [{"agentId": agent_id}]},
        }
        if session:
            payload["session"] = session

        response: httpx.Response | None = None
        for attempt in range(2):
            response = await self.client.post(
                self.url,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
                json=payload,
                timeout=timeout_s,
                follow_redirects=False,
            )
            if response.status_code != 429:
                break
            await asyncio.sleep(self.retry_delay_s)

        assert response is not None
        if response.status_code == 429:
            raise PlainError("Gemini Enterprise is out of quota (429).", 429)
        if response.status_code in (401, 403):
            raise PlainError(f"Your Google account couldn’t use this agent ({response.status_code}).", 403)
        if response.status_code == 404:
            raise PlainError("Gemini Enterprise has no agent with this ID (404).", 404)
        if response.status_code < 200 or response.status_code >= 300:
            raise PlainError(f"Gemini Enterprise could not answer ({response.status_code}).", 502)
        return read_google_answer(response.json(), self.engine_suffix)

    async def check(self, email: str) -> dict[str, dict[str, Any]]:
        if not self._token_for:
            raise PlainError("Token source is not configured.", 500)
        access_token = await self._token_for(email)
        out: dict[str, dict[str, Any]] = {}

        async def _one(role: str) -> None:
            started = time.monotonic()
            try:
                ans = await self.send(role, access_token, "PLUMBING CHECK. Reply with the single word OK.", 90.0)
                elapsed = time.monotonic() - started
                snippet = f": “{ans['text'][:60]}{'…' if len(ans['text']) > 60 else ''}”" if ans["text"] else " (an empty reply)"
                sess_hint = f" (session verified)" if ans.get("session") else ""
                out[role] = {"ok": True, "detail": f"Answered in {elapsed:.1f} s{snippet}.{sess_hint}", "session": ans.get("session", "")}
            except PlainError as err:
                out[role] = {"ok": False, "detail": err.message, "status": err.status}
            except Exception as err:
                out[role] = {"ok": False, "detail": f"No answer: {err}", "status": 502}

        await asyncio.gather(*(_one(r) for r in self.agent_ids.keys()))
        return out
