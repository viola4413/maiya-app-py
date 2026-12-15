"""Comprehensive pytest suite for Maiya Python + FastAPI foundation & 3-tier RBAC."""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent import GEAgentsClient, read_google_answer
from app.checks import background_state
from app.config import AppConfig
from app.crypto import TokenCrypto
from app.feishu import FeishuClient, block_text
from app.google_cloud import DriveFiles
from app.local_fakes import FakeAgents, FakeFeishu, LocalFiles, MemoryStore
from app.main import create_app
from app.rbac import ROLE_ADMIN, ROLE_EDITOR, ROLE_LEADER, Viewer, can_access_project, filter_visible_projects


def _make_test_app(*, base_url: str = "http://testserver", background_seconds: float | None = None, tweak=None):
    tmp_dir = Path("/tmp/maiya-py-plumbing-test")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    store = MemoryStore()
    feishu = FakeFeishu()
    files = LocalFiles(tmp_dir)
    agents = FakeAgents()

    async def _seed():
        await store.set("teams", "team-a", {"id": "team-a", "name": "北美一组"})
        await store.set("teams", "team-b", {"id": "team-b", "name": "欧美二组"})
        await store.set("people", "admin@example.com", {"email": "admin@example.com", "name": "Admin", "role": ROLE_ADMIN, "team_id": "", "active": True})
        await store.set("people", "leader-a@example.com", {"email": "leader-a@example.com", "name": "Leader A", "role": ROLE_LEADER, "team_id": "team-a", "active": True})
        await store.set("people", "editor-a@example.com", {"email": "editor-a@example.com", "name": "Editor A", "role": ROLE_EDITOR, "team_id": "team-a", "active": True})
        await store.set("people", "editor-b@example.com", {"email": "editor-b@example.com", "name": "Editor B", "role": ROLE_EDITOR, "team_id": "team-b", "active": True})

    asyncio.run(_seed())
    doc = feishu.add_document("t1", "Test doc", ["第1集", "PLUMBING TEST", "林夏：你好。"])
    bare = feishu.add_document("t2", "No marker", ["第1集"])
    if tweak:
        tweak(store=store, feishu=feishu, files=files, agents=agents)

    cfg = AppConfig(
        local=True,
        base_url=base_url,
        test_url="",
        version="maiya-py-00001-abc",
        session_secret="test-secret-key",
        admin_email="admin@example.com",
        background_seconds=background_seconds,
    )
    app = create_app(config=cfg, store=store, files=files, feishu=feishu, agents=agents, oauth=None)
    return app, store, feishu, doc, bare


def _sign_in(client: TestClient, email: str, origin: str = "http://testserver") -> None:
    r = client.post("/auth/local", data={"email": email}, headers={"origin": origin}, follow_redirects=False)
    assert r.status_code == 303
    assert "maiya" in client.cookies


def test_crypto_roundtrip_hmac_and_aes_gcm():
    c = TokenCrypto("super-secret")
    tok = c.make_session_value("admin@example.com")
    assert c.verify_session_value(tok) == "admin@example.com"
    assert c.verify_session_value(tok + "tampered") is None
    sealed = c.seal("1//0gRefreshTokenExample中文")
    assert c.open(sealed) == "1//0gRefreshTokenExample中文"


def test_all_8_checks_pass_and_only_marker_paragraph_rewritten():
    app, _store, feishu, doc, _bare = _make_test_app()
    client = TestClient(app)
    _sign_in(client, "admin@example.com")
    r = client.post("/checks", data={"docUrl": doc}, headers={"origin": "http://testserver"})
    assert r.status_code == 200
    assert r.text.count("✓ Working") == 8
    assert "All 8 checks passed." in r.text
    assert "maiya-py-00001-abc" in r.text
    lines = [block_text(b) for b in feishu.docs["t1"]["blocks"][1:]]
    assert lines[0] == "第1集"
    assert lines[1].startswith("PLUMBING TEST · 写入测试 · written ")
    assert lines[2] == "林夏：你好。"


def test_doc_without_marker_warns_without_writing():
    app, _store, feishu, _doc, bare = _make_test_app()
    client = TestClient(app)
    _sign_in(client, "admin@example.com")
    r = client.post("/checks", data={"docUrl": bare}, headers={"origin": "http://testserver"})
    assert "! Look at this" in r.text
    assert "found no paragraph starting with PLUMBING TEST" in r.text
    assert feishu.writes == 0


def test_3_tier_rbac_people_and_checks_isolation():
    app, _store, _feishu, _doc, _bare = _make_test_app()

    # 1. Admin sees all teams & users, can create team and add user, can open /checks
    admin_c = TestClient(app)
    _sign_in(admin_c, "admin@example.com")
    r_admin = admin_c.get("/people")
    assert r_admin.status_code == 200
    assert "editor-a@example.com" in r_admin.text
    assert "editor-b@example.com" in r_admin.text
    assert admin_c.get("/checks").status_code == 200

    # Create a new team and add a new editor
    r_team = admin_c.post("/teams", data={"team_id": "team-c", "team_name": "东南亚三组"}, headers={"origin": "http://testserver"}, follow_redirects=False)
    assert r_team.status_code == 303
    r_add = admin_c.post("/people", data={"email": "editor-c@example.com", "role": "editor", "team_id": "team-c"}, headers={"origin": "http://testserver"}, follow_redirects=False)
    assert r_add.status_code == 303
    assert "editor-c@example.com" in admin_c.get("/people").text

    # 2. Editor Leader (team-a) sees ONLY team-a members (read-only), cannot mutate /people or open /checks
    leader_c = TestClient(app)
    _sign_in(leader_c, "leader-a@example.com")
    r_leader = leader_c.get("/people")
    assert r_leader.status_code == 200
    assert "leader-a@example.com" in r_leader.text
    assert "editor-a@example.com" in r_leader.text
    assert "editor-b@example.com" not in r_leader.text
    assert "editor-c@example.com" not in r_leader.text
    assert leader_c.get("/checks").status_code == 403
    assert leader_c.post("/people", data={"email": "x@example.com", "role": "editor"}, headers={"origin": "http://testserver"}).status_code == 403

    # 3. Editor (team-a) can access Home, gets 403 on /people and /checks
    editor_c = TestClient(app)
    _sign_in(editor_c, "editor-a@example.com")
    assert editor_c.get("/").status_code == 200
    assert editor_c.get("/people").status_code == 403
    assert editor_c.get("/checks").status_code == 403


def test_reusable_project_acl_3_tier_guard():
    admin = Viewer(email="admin@example.com", name="A", role=ROLE_ADMIN)
    leader_a = Viewer(email="leader-a@example.com", name="LA", role=ROLE_LEADER, team_id="team-a")
    editor_a = Viewer(email="editor-a@example.com", name="EA", role=ROLE_EDITOR, team_id="team-a")
    editor_b = Viewer(email="editor-b@example.com", name="EB", role=ROLE_EDITOR, team_id="team-b")

    projects = [
        {"jobId": "p1", "team_id": "team-a", "owner_email": "editor-a@example.com", "assigned_editors": []},
        {"jobId": "p2", "team_id": "team-a", "owner_email": "other-a@example.com", "assigned_editors": ["editor-a@example.com"]},
        {"jobId": "p3", "team_id": "team-b", "owner_email": "editor-b@example.com", "assigned_editors": []},
    ]
    assert len(filter_visible_projects(admin, projects)) == 3
    assert [p["jobId"] for p in filter_visible_projects(leader_a, projects)] == ["p1", "p2"]
    assert [p["jobId"] for p in filter_visible_projects(editor_a, projects)] == ["p1", "p2"]
    assert [p["jobId"] for p in filter_visible_projects(editor_b, projects)] == ["p3"]
    assert not can_access_project(editor_b, projects[0])
    assert not can_access_project(leader_a, projects[2])


def test_background_work_runs_and_finishes():
    app, store, _feishu, _doc, _bare = _make_test_app(background_seconds=0.25)
    with TestClient(app) as client:
        _sign_in(client, "admin@example.com")
        r = client.post("/checks/background", headers={"origin": "http://testserver"}, follow_redirects=False)
        assert r.status_code == 303
        time.sleep(0.55)
        page = client.get("/checks").text
        assert "Finished: 8 of 8 steps" in page
    stalled = background_state({"startedAt": "2020-01-01T00:00:00Z", "seconds": 120, "beats": 1, "of": 8, "status": "running"})
    assert stalled["state"] == "bad"
    assert "--no-cpu-throttling" in stalled["fix"]


def test_candidate_test_address_and_origin_csrf_guard():
    main_host = "maiya-abc123-de.a.run.app"
    tagged_host = "candidate---" + main_host
    app, _store, _feishu, _doc, _bare = _make_test_app(base_url="https://" + main_host)
    client = TestClient(app, base_url="https://" + tagged_host)
    r = client.post("/auth/local", data={"email": "admin@example.com"}, headers={"origin": "https://" + tagged_host}, follow_redirects=False)
    assert r.status_code == 303
    assert "Test address." in client.get("/").text
    bad = client.post("/auth/local", data={"email": "admin@example.com"}, headers={"origin": "https://evil.example"})
    assert bad.status_code == 403


def test_mocked_real_clients_feishu_drive_and_ge_agents():
    async def _run():
        # 1. Feishu client write & read back
        paragraphs = {"p1": "PLUMBING TEST"}
        seen: list[str] = []

        def feishu_handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            seen.append(f"{request.method} {u.split('?')[0]}")
            if u.endswith("/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tt", "expire": 7200})
            if "/blocks/batch_update" in u:
                body = json.loads(request.content)
                for req in body["requests"]:
                    paragraphs[req["block_id"]] = "".join(e["text_run"]["content"] for e in req["update_text_elements"]["elements"])
                return httpx.Response(200, json={"code": 0, "data": {}})
            if "/blocks" in u:
                items = [{"block_id": bid, "block_type": 2, "text": {"elements": [{"text_run": {"content": txt}}]}} for bid, txt in paragraphs.items()]
                return httpx.Response(200, json={"code": 0, "data": {"items": items, "has_more": False}})
            return httpx.Response(200, json={"code": 0, "data": {"document": {"title": "Test doc"}}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(feishu_handler)) as fc:
            feishu = FeishuClient("a", "s", client=fc)
            d = await feishu.document("https://x.feishu.cn/docx/AbC123")
            await feishu.update(d["document_id"], [{"block_id": "p1", "elements": [{"text_run": {"content": "PLUMBING TEST · 写入测试"}}]}], "k")
            assert block_text((await feishu.blocks(d["document_id"]))[0]) == "PLUMBING TEST · 写入测试"
            assert "PATCH https://open.feishu.cn/open-apis/docx/v1/documents/AbC123/blocks/batch_update" in seen

        # 2. Drive client team-scoped trashFolder
        drive_calls: list[tuple[str, str, str]] = []

        def drive_handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            drive_calls.append((request.method, u, request.content.decode("utf-8", errors="ignore")))
            if "/files?" in u:
                return httpx.Response(200, json={"files": [{"id": "F9", "name": "Plumbing check · x"}]})
            return httpx.Response(200, json={"id": "F9"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(drive_handler)) as dc:
            drive = DriveFiles("ROOT", token_fn=lambda: asyncio.sleep(0, result="t"), client=dc)
            assert await drive.trash_folder({"title": "Plumbing check", "jobId": "x", "team_id": "team-a"}) is True
            assert drive_calls[-1][0] == "PATCH"
            assert json.loads(drive_calls[-1][2]) == {"trashed": True}

        # 3. GE Agents client: leading whitespace stripped, session verified, 403/404 differentiated
        engine_sess = "projects/p/locations/global/collections/default_collection/engines/app/sessions/1"

        def ge_handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["Authorization"] == "Bearer token-for-admin@example.com"
            agent_id = json.loads(request.content)["agentsSpec"]["agentSpecs"][0]["agentId"]
            if agent_id == "L":
                return httpx.Response(404)
            if agent_id == "E":
                return httpx.Response(403)
            return httpx.Response(
                200,
                json=[
                    {"answer": {"replies": [{"groundedContent": {"content": {"text": "     ", "thought": False}}}]}},
                    {"answer": {"state": "SUCCEEDED", "replies": [{"groundedContent": {"content": {"text": "OK"}}}]}, "sessionInfo": {"session": engine_sess}},
                ],
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(ge_handler)) as gc:
            agents = GEAgentsClient(
                project="p",
                app_id="app",
                agent_ids={"reader": "R", "localizer": "L", "editor": "E"},
                token_for=lambda e: asyncio.sleep(0, result=f"token-for-{e}"),
                client=gc,
                retry_delay_s=0.01,
            )
            res = await agents.check("admin@example.com")
            assert res["reader"]["ok"] is True
            assert "“OK”" in res["reader"]["detail"]
            assert res["reader"]["session"] == engine_sess
            assert res["localizer"]["status"] == 404
            assert res["editor"]["status"] == 403

    asyncio.run(_run())
