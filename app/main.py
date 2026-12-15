"""FastAPI single-container BFF for Maiya foundation & 3-tier RBAC shell."""
from __future__ import annotations

import asyncio
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from . import pages
from .agent import GEAgentsClient
from .checks import BACKGROUND_SECONDS, MARKER, background_state, run_checks, start_background
from .config import AppConfig, load_config
from .crypto import TokenCrypto
from .errors import PlainError
from .feishu import FeishuClient
from .google_cloud import DriveFiles, FirestoreStore, GoogleOAuth, make_service_token
from .local_fakes import FakeAgents, FakeFeishu, LocalFiles, MemoryStore
from .rbac import (
    ROLE_ADMIN,
    ROLE_EDITOR,
    ROLE_LEADER,
    Viewer,
    can_manage_people,
    can_run_checks,
    can_view_people,
    filter_visible_people,
    normalize_role,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TEAM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def create_app(
    *,
    config: AppConfig,
    store: Any,
    files: Any,
    feishu: Any,
    agents: Any,
    oauth: GoogleOAuth | None,
) -> FastAPI:
    app = FastAPI(title="Maiya Python BFF Foundation", docs_url=None, redoc_url=None)
    crypto = TokenCrypto(config.session_secret)

    base_parsed = urlparse(config.base_url)
    base_origin = f"{base_parsed.scheme}://{base_parsed.netloc}".lower()
    test_origin = ""
    if config.test_url:
        tp = urlparse(config.test_url)
        test_origin = f"{tp.scheme}://{tp.netloc}".lower()

    def origin_of(req: Request) -> str:
        host = (req.headers.get("host") or "").lower()
        here = f"{base_parsed.scheme}://{host}"
        if here == base_origin or (test_origin and here == test_origin):
            return here
        if base_parsed.hostname and base_parsed.hostname.endswith(".run.app") and re.match(r"^[a-z0-9-]+---", host):
            stripped = re.sub(r"^[a-z0-9-]+---", "", host)
            if stripped == base_parsed.netloc.lower():
                return here
        return base_origin

    tokens_cache: dict[str, dict[str, Any]] = {}

    async def token_for(email: str) -> str:
        if config.local:
            return "local-token"
        cached = tokens_cache.get(email)
        if cached and cached["expires"] > time.time() + 120:
            return cached["access"]
        person = await store.get("people", email)
        if not person or not person.get("refresh"):
            raise PlainError(f"No saved Google sign-in for {email}. Sign out and sign in again.", 403)
        assert oauth is not None
        try:
            fresh = await oauth.refresh(crypto.open(person["refresh"]))
        except PlainError:
            raise
        except Exception as err:
            raise PlainError("The saved sign-in can’t be read (was SESSION_SECRET changed?). Sign out and sign in again.", 403) from err
        tokens_cache[email] = fresh
        return fresh["access"]

    if hasattr(agents, "set_token_source"):
        agents.set_token_source(token_for)

    def _set_session_cookie(resp: RedirectResponse, email: str, secure: bool) -> None:
        resp.set_cookie(
            key="maiya",
            value=crypto.make_session_value(email),
            path="/",
            httponly=True,
            samesite="lax",
            max_age=14 * 86400,
            secure=secure,
        )

    async def viewer_of(req: Request) -> Viewer | None:
        raw = req.cookies.get("maiya")
        if not raw:
            return None
        email = crypto.verify_session_value(raw)
        if not email:
            return None
        person = await store.get("people", email)
        if not person or person.get("active") is False:
            return None
        role = ROLE_ADMIN if email == config.admin_email else normalize_role(person.get("role"))
        here = origin_of(req)
        return Viewer(
            email=email,
            name=person.get("name", ""),
            role=role,
            team_id=person.get("team_id", ""),
            test_address=(here != base_origin),
            main_address=base_origin,
        )

    async def _team_name(team_id: str) -> str:
        if not team_id:
            return ""
        t = await store.get("teams", team_id)
        return (t or {}).get("name", team_id)

    def _check_origin(req: Request) -> PlainTextResponse | None:
        here = origin_of(req)
        if req.method == "POST" and (req.headers.get("origin") or "").lower() != here:
            return PlainTextResponse("Open the app from its own address.", status_code=403)
        return None

    def _html(content: str, status_code: int = 200) -> HTMLResponse:
        return HTMLResponse(content=content, status_code=status_code, headers={"Cache-Control": "no-store"})

    @app.exception_handler(PlainError)
    async def _plain_exc(_req: Request, exc: PlainError) -> HTMLResponse:
        status = exc.status if 400 <= exc.status < 600 else 400
        return _html(
            pages.page("Problem", None, f'<div class="paper"><h1>Something went wrong</h1><p>{pages.esc(exc.message)}</p><a class="btn" href="/">Home</a></div>'),
            status_code=status,
        )

    @app.get("/healthz")
    async def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok", headers={"Cache-Control": "no-store"})

    @app.get("/auth/login")
    async def auth_login(req: Request):
        here = origin_of(req)
        secure = here.startswith("https:")
        if config.local:
            teams = {t["id"]: t.get("name", t["id"]) for t in await store.list("teams")}
            return _html(pages.sign_in(local=True, people=await store.list("people"), teams=teams))
        assert oauth is not None
        state = secrets.token_urlsafe(16)
        resp = RedirectResponse(oauth.login_url(state, f"{here}/auth/callback"), status_code=303)
        resp.set_cookie("maiya_state", state, path="/auth", httponly=True, samesite="lax", max_age=600, secure=secure)
        return resp

    @app.get("/auth/callback")
    async def auth_callback(req: Request):
        here = origin_of(req)
        secure = here.startswith("https:")
        state = req.query_params.get("state", "")
        if not state or state != req.cookies.get("maiya_state"):
            return _html(pages.sign_in(message="Sign-in expired. Try again."), status_code=400)
        assert oauth is not None
        who = await oauth.exchange(req.query_params.get("code", ""), f"{here}/auth/callback")
        person = await store.get("people", who["email"])
        if not person and who["email"] == config.admin_email:
            person = {"email": who["email"], "role": ROLE_ADMIN, "team_id": "", "active": True, "addedAt": _now_iso()}
        if not person or person.get("active") is False:
            return _html(pages.sign_in(message=f"{who['email']} isn’t on the list. Ask your admin to add you."), status_code=403)
        updated = {
            **person,
            "name": who.get("name") or person.get("name", ""),
            "lastSignIn": _now_iso(),
        }
        if who.get("refresh"):
            updated["refresh"] = crypto.seal(who["refresh"])
        await store.set("people", who["email"], updated)
        tokens_cache[who["email"]] = {"access": who["access"], "expires": who["expires"]}
        resp = RedirectResponse("/", status_code=303)
        _set_session_cookie(resp, who["email"], secure)
        return resp

    @app.post("/auth/local")
    async def auth_local(req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        if not config.local:
            return RedirectResponse("/auth/login", status_code=303)
        form = await req.form()
        email = str(form.get("email", "")).strip().lower()
        person = await store.get("people", email)
        if not person or person.get("active") is False:
            return RedirectResponse("/auth/login", status_code=303)
        await store.update("people", email, {"lastSignIn": _now_iso()})
        resp = RedirectResponse("/", status_code=303)
        _set_session_cookie(resp, email, origin_of(req).startswith("https:"))
        return resp

    @app.get("/auth/logout")
    async def auth_logout():
        resp = RedirectResponse("/auth/login", status_code=303)
        resp.delete_cookie("maiya", path="/")
        return resp

    @app.get("/")
    async def index(req: Request):
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        return _html(pages.home(viewer, team_name=await _team_name(viewer.team_id)))

    # ---- People & Teams (3-tier RBAC: Admin full CRUD, Editor Leader team-scoped read-only, Editor 403)
    @app.get("/people")
    async def people_get(req: Request):
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_view_people(viewer):
            return _html(pages.page("Access denied", viewer, '<div class="paper"><h1>Access denied</h1><p>This page requires Admin or Editor Leader permissions.</p></div>'), status_code=403)
        all_people = await store.list("people")
        visible = filter_visible_people(viewer, all_people)
        teams = await store.list("teams")
        return _html(pages.people_page(viewer, visible, teams))

    @app.post("/teams")
    async def teams_create(req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_manage_people(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1></div>'), status_code=403)
        form = await req.form()
        tid = str(form.get("team_id", "")).strip().lower()
        tname = str(form.get("team_name", "")).strip()
        if not TEAM_ID_RE.match(tid) or not tname:
            return _html(pages.people_page(viewer, await store.list("people"), await store.list("teams"), "Team ID must be lowercase alphanumeric/hyphen and Team Name is required."), status_code=400)
        await store.set("teams", tid, {"id": tid, "name": tname, "createdAt": _now_iso()})
        return RedirectResponse("/people", status_code=303)

    @app.post("/teams/{team_id}/delete")
    async def teams_delete(team_id: str, req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_manage_people(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1></div>'), status_code=403)
        await store.remove("teams", team_id)
        return RedirectResponse("/people", status_code=303)

    @app.post("/people")
    async def people_add(req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_manage_people(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1></div>'), status_code=403)
        form = await req.form()
        clean = str(form.get("email", "")).strip().lower()
        role = normalize_role(str(form.get("role", ROLE_EDITOR)))
        team_id = str(form.get("team_id", "")).strip().lower()
        if not EMAIL_RE.match(clean):
            return _html(pages.people_page(viewer, await store.list("people"), await store.list("teams"), "That email doesn’t look right."), status_code=400)
        if not await store.get("people", clean):
            await store.set("people", clean, {"email": clean, "role": role, "team_id": team_id, "active": True, "addedAt": _now_iso()})
        return RedirectResponse("/people", status_code=303)

    @app.post("/people/{email}/{action}")
    async def people_action(email: str, action: str, req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_manage_people(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1></div>'), status_code=403)
        target_email = email.strip().lower()
        person = await store.get("people", target_email)
        if person and target_email != viewer.email:
            if action == "delete" and person.get("active") is False:
                await store.remove("people", target_email)
            elif action in ("on", "off"):
                await store.update("people", target_email, {"active": action == "on"})
            elif action == "update":
                form = await req.form()
                await store.update(
                    "people",
                    target_email,
                    {
                        "role": normalize_role(str(form.get("role", person.get("role", ROLE_EDITOR)))),
                        "team_id": str(form.get("team_id", "")).strip().lower(),
                    },
                )
        return RedirectResponse("/people", status_code=303)

    # ---- Plumbing checks (Admin only)
    async def _checks_view(req: Request, viewer: Viewer, *, results: list[dict[str, Any]] | None = None, doc_url: str = "") -> HTMLResponse:
        here = origin_of(req)
        on_test = here != base_origin
        seconds = config.background_seconds or BACKGROUND_SECONDS
        about = [
            ("Version", config.version or ("Local test" if config.local else "Not set")),
            ("Opened at", f"{here} ({'test address' if on_test else 'main address'})"),
            ("Mode", "Local test with stand-ins (Python + FastAPI)" if config.local else "Cloud (Python + FastAPI)"),
        ]
        bg = background_state(await store.get("checks", "background"))
        return _html(
            pages.checks_page(
                viewer,
                about=about,
                results=results,
                doc_url=doc_url,
                background=bg,
                seconds=seconds,
                marker=MARKER,
                team_name=await _team_name(viewer.team_id),
            )
        )

    @app.get("/checks")
    async def checks_get(req: Request):
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_run_checks(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1><p>This page is for the admin.</p></div>'), status_code=403)
        return await _checks_view(req, viewer)

    @app.post("/checks")
    async def checks_post(req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_run_checks(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1><p>This page is for the admin.</p></div>'), status_code=403)
        form = await req.form()
        doc_url = str(form.get("docUrl", "")).strip()
        results = await run_checks(store=store, files=files, feishu=feishu, agents=agents, token_for=token_for, email=viewer.email, doc_url=doc_url)
        return await _checks_view(req, viewer, results=results, doc_url=doc_url)

    @app.post("/checks/background")
    async def checks_background(req: Request):
        bad = _check_origin(req)
        if bad:
            return bad
        viewer = await viewer_of(req)
        if not viewer:
            return RedirectResponse("/auth/login", status_code=303)
        if not can_run_checks(viewer):
            return _html(pages.page("Admin only", viewer, '<div class="paper"><h1>Admin only</h1></div>'), status_code=403)
        seconds = config.background_seconds or BACKGROUND_SECONDS
        await start_background(store, seconds=seconds, revision=config.version)
        return RedirectResponse("/checks", status_code=303)

    app.state.token_for = token_for
    return app


def create_default_app() -> FastAPI:
    cfg = load_config()
    if cfg.local:
        store = MemoryStore()
        feishu = FakeFeishu()
        files = LocalFiles(Path.cwd() / "local-data")
        agents = FakeAgents()

        # Seed 2 teams and 4 personas synchronously so uvicorn's running event loop isn't nested
        now = _now_iso()
        store.data["teams"] = {
            "team-a": {"id": "team-a", "name": "北美一组", "createdAt": now},
            "team-b": {"id": "team-b", "name": "欧美二组", "createdAt": now},
        }
        store.data["people"] = {
            cfg.admin_email: {"email": cfg.admin_email, "name": "Admin User", "role": ROLE_ADMIN, "team_id": "", "active": True, "addedAt": now},
            "leader-a@example.com": {"email": "leader-a@example.com", "name": "Leader A", "role": ROLE_LEADER, "team_id": "team-a", "active": True, "addedAt": now},
            "editor-a@example.com": {"email": "editor-a@example.com", "name": "Editor A", "role": ROLE_EDITOR, "team_id": "team-a", "active": True, "addedAt": now},
            "editor-b@example.com": {"email": "editor-b@example.com", "name": "Editor B", "role": ROLE_EDITOR, "team_id": "team-b", "active": True, "addedAt": now},
        }
        test_doc_url = feishu.add_document("testdoc", "Plumbing test doc", ["第1集", "林夏：你好。", "PLUMBING TEST"])
        print(f"Test doc link: {test_doc_url}")
        print(f"Maiya Python BFF is running on {cfg.base_url} (local test mode)")
        return create_app(config=cfg, store=store, files=files, feishu=feishu, agents=agents, oauth=None)

    token_fn = make_service_token()
    store = FirestoreStore(project=cfg.firestore_project, database=cfg.firestore_database, token_fn=token_fn)
    files = DriveFiles(root_folder_id=cfg.drive_folder_id, token_fn=token_fn)
    feishu = FeishuClient(app_id=cfg.feishu_app_id, app_secret=cfg.feishu_app_secret, base=cfg.feishu_base)
    agents = GEAgentsClient(
        project=cfg.ge_project,
        location=cfg.ge_location,
        app_id=cfg.ge_app,
        agent_ids={"reader": cfg.ge_reader_agent, "localizer": cfg.ge_localizer_agent, "editor": cfg.ge_editing_agent},
    )
    oauth = GoogleOAuth(client_id=cfg.google_client_id, client_secret=cfg.google_client_secret, base_url=cfg.base_url)
    return create_app(config=cfg, store=store, files=files, feishu=feishu, agents=agents, oauth=oauth)

