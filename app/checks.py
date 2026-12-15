"""Plumbing checks (8 live checks + background CPU keepalive heartbeat)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Callable, Awaitable

from .errors import PlainError
from .feishu import block_text

MARKER = "PLUMBING TEST"
BACKGROUND_SECONDS = 120.0
_BG_TASKS: set[asyncio.Task[Any]] = set()


def _said(err: BaseException) -> str:
    return err.message if isinstance(err, PlainError) else str(err)


async def _within(seconds: float, coro: Awaitable[Any]) -> Any:
    try:
        return await asyncio.wait_for(coro, timeout=seconds)
    except asyncio.TimeoutError as err:
        raise PlainError(f"no answer after {int(seconds)} seconds", 504) from err


async def run_checks(
    *,
    store: Any,
    files: Any,
    feishu: Any,
    agents: Any,
    token_for: Callable[[str], Awaitable[str]],
    email: str,
    doc_url: str = "",
    now: Callable[[], datetime] | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    stamp = (now() if now else datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")

    async def check(name: str, fix: str, work: Callable[[], Awaitable[dict[str, Any]]], timeout_s: float = 45.0) -> dict[str, Any]:
        row: dict[str, Any] = {"name": name, "ok": False, "detail": "", "fix": fix}
        results.append(row)
        try:
            res = await _within(timeout_s, work())
            row.update({"ok": True, **res})
            if row["ok"] is True:
                row["fix"] = ""
        except Exception as err:
            row["detail"] = _said(err)
        return row

    async def _firestore() -> dict[str, Any]:
        val = {"at": stamp, "by": email, "text": "Plumbing check 写入测试 ✓"}
        await store.set("checks", "plumbing", val)
        back = await store.get("checks", "plumbing")
        await store.remove("checks", "plumbing")
        if not back or back.get("at") != val["at"] or back.get("text") != val["text"]:
            return {"ok": False, "detail": "A test record was saved but didn’t read back the same (Chinese text included)."}
        return {"detail": "Saved a record with Chinese text, read it back unchanged, and removed it."}

    async def _drive() -> dict[str, Any]:
        folder = await files.check()
        if not folder.get("ok"):
            return folder
        proj = {"title": "Plumbing check", "jobId": stamp.replace(":", "-").replace(".", "-"), "team_id": "plumbing"}
        content = f'{{"at":"{stamp}","text":"写入测试 · plumbing check"}}'
        await files.write(proj, "check.json", content, "application/json")
        await files.write(proj, "nested/check.json", content, "application/json")
        a, b = await files.read(proj, "check.json"), await files.read(proj, "nested/check.json")
        cleaned = await files.trash_folder(proj)
        if a != content or b != content:
            return {"ok": False, "detail": "Test files were saved but didn’t read back the same."}
        return {
            "detail": folder["detail"]
            + " Wrote two test files (in a team-scoped sub-folder), read them back unchanged"
            + (", and moved the test folder to the bin." if cleaned else ".")
        }

    async def _feishu_app() -> dict[str, Any]:
        await feishu.sign_in()
        return {"detail": "Signed in as the Feishu in-house app."}

    async def _feishu_doc() -> dict[str, Any]:
        doc = await feishu.document(doc_url)
        blocks = await feishu.blocks(doc["document_id"])
        opened = f"Opened “{doc['title']}” ({len(blocks)} blocks)"
        target = next((b for b in blocks if block_text(b).startswith(MARKER)), None)
        if not target:
            return {
                "ok": "warn",
                "detail": f"{opened}, but found no paragraph starting with {MARKER}, so nothing was written.",
                "fix": f"Add a paragraph that starts with {MARKER} to the test doc, then run the checks again.",
            }
        text = f"{MARKER} · 写入测试 · written {stamp}"
        await feishu.update(
            doc["document_id"],
            [{"block_id": target["block_id"], "elements": [{"text_run": {"content": text}}]}],
            f"plumbing:{stamp}",
        )
        back_blocks = await feishu.blocks(doc["document_id"])
        back = next((b for b in back_blocks if b["block_id"] == target["block_id"]), None)
        if block_text(back) != text:
            return {"ok": False, "detail": f"{opened}. Wrote the test paragraph, but it didn’t read back the same."}
        edit_note = ""
        try:
            if await feishu.can_edit(doc["document_id"]):
                edit_note = " Feishu also confirms the app may edit it."
        except Exception:
            pass
        return {"detail": f"{opened}. Rewrote the {MARKER} paragraph with Chinese and English and read it back unchanged.{edit_note}"}

    # Launch independent infrastructure checks in parallel
    infra_tasks = [
        asyncio.create_task(
            check(
                "Firestore: write, read back, remove",
                "Give the service account the Cloud Datastore User role, and check that the Firestore database exists (Native mode) and FIRESTORE_DATABASE names it.",
                _firestore,
            )
        ),
        asyncio.create_task(
            check(
                "Drive shared folder: write, read back, clean up",
                "Check DRIVE_FOLDER_ID, and add the service account to the shared drive as Content manager.",
                _drive,
            )
        ),
        asyncio.create_task(
            check(
                "Feishu app: sign in",
                "Check FEISHU_APP_ID and the Feishu app secret, and that the app’s latest version is released and approved in the Feishu developer console.",
                _feishu_app,
            )
        ),
    ]
    if doc_url:
        infra_tasks.append(
            asyncio.create_task(
                check(
                    "Feishu test doc: open, write, read back",
                    "Share the test doc with the Feishu app with edit access, and check the app has document read and edit permissions.",
                    _feishu_doc,
                    timeout_s=60.0,
                )
            )
        )

    # Check Google sign-in first because GE agents require the user's OAuth token
    async def _signin() -> dict[str, Any]:
        await token_for(email)
        return {"detail": "Your saved sign-in gives a working Google token for Gemini Enterprise."}

    sign_in = await check(
        "Your Google sign-in",
        "Sign out and sign in again. If it keeps failing, check the OAuth client ID and secret.",
        _signin,
    )

    agent_names = {
        "reader": "Agent: GE_READER_AGENT",
        "localizer": "Agent: GE_LOCALIZER_AGENT",
        "editor": "Agent: GE_EDITING_AGENT",
    }

    def _fix_for(r: dict[str, Any]) -> str:
        st = r.get("status")
        if st == 403:
            return "Check that your account has a Gemini Enterprise licence and the agent is shared with you."
        if st == 404:
            return "Check the agent ID, GE_APP and GE_LOCATION."
        if st == 429:
            return "Check the project’s Gemini Enterprise quota, or try again later."
        return "Open the Gemini Enterprise app and check that the agent is there and answers."

    if sign_in["ok"] is True:
        try:
            answers = await _within(120.0, agents.check(email))
        except Exception as err:
            answers = {r: {"ok": False, "detail": _said(err)} for r in agent_names}
        for role, label in agent_names.items():
            r = answers.get(role) or {"ok": False, "detail": "This agent isn’t set up."}
            results.append({"name": label, "ok": r.get("ok", False), "detail": r.get("detail", ""), "fix": "" if r.get("ok") else _fix_for(r)})
    else:
        for label in agent_names.values():
            results.append({"name": label, "ok": False, "detail": "Not checked: your Google sign-in isn’t working.", "fix": "Fix your Google sign-in first."})

    await asyncio.gather(*infra_tasks)

    order = [
        "Firestore: write, read back, remove",
        "Drive shared folder: write, read back, clean up",
        "Feishu app: sign in",
        "Feishu test doc: open, write, read back",
        "Your Google sign-in",
        *agent_names.values(),
    ]
    return sorted(results, key=lambda item: order.index(item["name"]) if item["name"] in order else 999)


async def start_background(store: Any, seconds: float = BACKGROUND_SECONDS, beats: int = 8, revision: str = "") -> str:
    at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    await store.set("checks", "background", {"startedAt": at, "seconds": seconds, "beats": 0, "of": beats, "status": "running", "revision": revision})

    async def _runner() -> None:
        interval = seconds / beats
        for n in range(1, beats + 1):
            await asyncio.sleep(interval)
            patch: dict[str, Any] = {"beats": n}
            if n >= beats:
                patch["status"] = "finished"
                patch["finishedAt"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            try:
                await store.update("checks", "background", patch)
            except Exception:
                pass

    task = asyncio.create_task(_runner())
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return at


def background_state(b: dict[str, Any] | None, now_ts: float | None = None) -> dict[str, Any]:
    if not b:
        return {"state": "none"}
    started_ts = datetime.fromisoformat(b["startedAt"].replace("Z", "+00:00")).timestamp()
    if b.get("status") == "finished":
        finished_ts = datetime.fromisoformat(b["finishedAt"].replace("Z", "+00:00")).timestamp()
        took = round(finished_ts - started_ts)
        return {"state": "ok", "text": f"Finished: {b['beats']} of {b['of']} steps in {took} s after the page answered."}
    cur = datetime.now(timezone.utc).timestamp() if now_ts is None else now_ts
    late = (cur - started_ts) > (float(b["seconds"]) + 60.0)
    if late:
        return {
            "state": "bad",
            "text": f"Stopped at step {b['beats']} of {b['of']}. Background work isn’t running after the page answers.",
            "fix": "Deploy with --no-cpu-throttling and --min-instances 1.",
        }
    return {"state": "running", "text": f"Running: step {b['beats']} of {b['of']}. Reload this page in a minute or two."}
