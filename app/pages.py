"""HTML views matching Maiya's warm paper design system, upgraded with 3-tier RBAC & Teams."""
from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote

from .rbac import ROLE_ADMIN, ROLE_EDITOR, ROLE_LABELS, ROLE_LEADER, Viewer


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


CSS = """
*{box-sizing:border-box}body{margin:0;background:#f3ece2;color:#1c1917;font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif}
a{color:#2c4a6f}header{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;min-height:48px;padding:8px 24px;background:#faf6ee;border-bottom:1px solid #e7ded0}
.brand{display:flex;align-items:center;gap:10px;font-size:13.5px}.brand a{color:#1c1917;font-weight:700;text-decoration:none}.dot{color:#a8a29e}
.role{font-size:11.5px;font-weight:700;color:#2c4a6f;background:rgba(44,74,111,.08);border:1px solid rgba(44,74,111,.2);padding:2px 8px;border-radius:4px;letter-spacing:.04em}
.role.leader{color:#92400e;background:#fef3c7;border-color:#fde68a}
.team-badge{font-size:11.5px;color:#57534e;background:#efe8dc;border:1px solid #e6ddce;padding:2px 8px;border-radius:4px}
.right{display:flex;align-items:center;gap:10px;font-size:12.5px;color:#57534e}.btn{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:12.5px;font-weight:500;padding:6px 12px;border:1px solid #e7ded0;border-radius:6px;background:#faf6ee;color:#1c1917;cursor:pointer;text-decoration:none}
.btn:hover{background:#f1ebd9;border-color:#d8cebc}.primary{background:#2c4a6f;border-color:#2c4a6f;color:#fff;font-weight:600}.primary:hover{background:#1d3350;border-color:#1d3350}
main{max-width:1100px;margin:28px auto;padding:0 24px}.paper{background:#faf6ee;border:1px solid #e6ddce;border-radius:4px;box-shadow:0 1px 2px rgba(28,25,23,.05),0 4px 14px rgba(28,25,23,.05);padding:28px 32px;margin-bottom:22px}
h1{font-family:Charter,"Bitstream Charter","Iowan Old Style",Georgia,Cambria,serif;font-size:24px;margin:0 0 6px}h2{font-family:Charter,Georgia,serif;font-size:15px;text-transform:uppercase;letter-spacing:.05em;border-left:3px solid #2c4a6f;padding-left:10px;margin:0 0 14px}
.muted{color:#78716c;font-size:12.5px}
.tiles{display:flex;flex-wrap:wrap;gap:14px;margin-top:16px}.tile{flex:1 1 260px;display:flex;flex-direction:column;gap:4px;padding:16px 18px;border:1px solid #e6ddce;border-radius:6px;background:#fff;color:#1c1917;text-decoration:none}
.tile:hover{border-color:#2c4a6f}.tile b{font-size:15px;white-space:nowrap}.tile span{color:#57534e;font-size:12.5px}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:#78716c;font-weight:700;padding:8px 10px;border-bottom:1px solid #e6ddce}
td{padding:10px;border-bottom:1px solid #efe8dc;vertical-align:middle}
label.field{display:block;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#57534e;margin:14px 0 6px}
input[type=url],input[type=email],input[type=text],select{width:100%;font:inherit;padding:8px 10px;border:1px solid #e6ddce;border-radius:6px;background:#fff}
.ok{color:#15803d}.bad{color:#b91c1c}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}.alertbox{background:#fff;border:1px solid #fde68a;border-left:3px solid #eab308;border-radius:6px;padding:10px 14px;margin:12px 0}
.testbar{background:#fef3c7;border-bottom:1px solid #fde68a;color:#78350f;font-size:12.5px;padding:8px 24px}
.check{white-space:nowrap;font-weight:600}.check.yes{color:#15803d}.check.no{color:#b91c1c}.check.warn{color:#b45309}
dl.facts{display:grid;grid-template-columns:max-content 1fr;gap:6px 18px;margin:0;font-size:13px}dl.facts dt{color:#78716c}dl.facts dd{margin:0}
.scope-box{background:#fff;border:1px solid #e6ddce;border-radius:6px;padding:14px 18px;margin-top:18px;font-size:13px}
.scope-box ul{margin:8px 0 0;padding-left:18px}
input[type=url]:disabled,button:disabled{opacity:.6;cursor:default}
"""


def page(title: str, viewer: Viewer | None, body: str, *, home: bool = False, script: str = "", team_name: str = "") -> str:
    role_cls = " leader" if viewer and viewer.role == ROLE_LEADER else ""
    badge = ""
    if viewer:
        badge = f'<span class="dot">·</span><span class="role{role_cls}">{esc(viewer.role_label)}</span>'
        if team_name:
            badge += f'<span class="team-badge">{esc(team_name)}</span>'
    right = ""
    if viewer:
        home_btn = "" if home else '<a class="btn" href="/">Home</a>'
        right = f'<div class="right">{home_btn}<span>{esc(viewer.email)}</span><a class="btn" href="/auth/logout">Sign out</a></div>'
    testbar = (
        f'<div class="testbar"><b>Test address.</b> The main address is {esc(viewer.main_address)}.</div>'
        if viewer and viewer.test_address
        else ""
    )
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)} · Maiya Python BFF</title><style>{CSS}</style></head><body>"
        f'<header><div class="brand"><a href="/">Maiya · FastAPI Foundation</a>{badge}</div>{right}</header>'
        f"{testbar}<main>{body}</main>{('<script>' + script + '</script>') if script else ''}</body></html>"
    )


def sign_in(*, local: bool = False, people: list[dict[str, Any]] | None = None, teams: dict[str, str] | None = None, message: str = "") -> str:
    teams = teams or {}
    if local:
        buttons = []
        for p in sorted(people or [], key=lambda x: (0 if x.get("role") == ROLE_ADMIN else 1 if x.get("role") == ROLE_LEADER else 2, x.get("email", ""))):
            if p.get("active") is False:
                continue
            role_label = ROLE_LABELS.get(p.get("role", ROLE_EDITOR), "Editor")
            tname = teams.get(p.get("team_id", ""), "")
            extra = f" · {tname}" if tname else ""
            buttons.append(
                f'<button class="btn" name="email" value="{esc(p["email"])}" style="margin:4px">'
                f'{esc(p["email"])} · <b>{esc(role_label)}</b>{esc(extra)}</button>'
            )
        body = (
            '<h1>Sign in (Local Test Mode)</h1>'
            '<p class="muted">Select a persona below to test 3-tier RBAC (Admin / Editor Leader / Editor) and Plumbing Checks with zero external dependencies.</p>'
            f'<form method="post" action="/auth/local" style="margin-top:14px">{"".join(buttons)}</form>'
        )
    else:
        body = (
            "<h1>Maiya</h1>"
            '<p class="muted">Sign in with the Google Workspace account your admin added.</p>'
            '<a class="btn primary" href="/auth/login">Sign in with Google</a>'
        )
    err = f'<p class="bad">{esc(message)}</p>' if message else ""
    return page("Sign in", None, f'<div class="paper" style="max-width:580px;margin:60px auto">{err}{body}</div>')


def home(viewer: Viewer, team_name: str = "") -> str:
    tiles = []
    if viewer.role == ROLE_ADMIN:
        tiles.append('<a class="tile" href="/people"><b>People &amp; Teams</b><span>Manage groups, 3-tier roles (Admin / Leader / Editor), and active status</span></a>')
        tiles.append('<a class="tile" href="/checks"><b>Plumbing checks</b><span>Firestore, team-scoped Shared Drive, Feishu API, OAuth, 3 GE Agents &amp; background work</span></a>')
        scope_items = [
            "<b>Firestore RBAC</b>: Full access to all teams, people, projects, records, and alerts.",
            "<b>Shared Drive</b>: Manager access on root <code>Maiya Records/</code> folder.",
            "<b>Gemini Enterprise</b>: Calls all 3 agents via user OAuth token; can run live diagnostics.",
        ]
    elif viewer.role == ROLE_LEADER:
        tiles.append('<a class="tile" href="/people"><b>My Team Members</b><span>View editors assigned to your team (read-only)</span></a>')
        scope_items = [
            f"<b>Firestore RBAC</b>: Scoped strictly to team <b>{esc(team_name or viewer.team_id)}</b> (cannot view other teams or admin diagnostics).",
            f"<b>Shared Drive</b>: Viewer (read-only) on <code>Maiya Records/Group_{esc(viewer.team_id or 'unassigned')}/</code>.",
            "<b>Gemini Enterprise</b>: Signed in via Google OAuth; ready to invoke shared GE agents under own licence.",
        ]
    else:
        scope_items = [
            "<b>Firestore RBAC</b>: Scoped strictly to scripts owned by or assigned to <b>you</b> (403 on other editors’ projects, /people, and /checks).",
            "<b>Shared Drive</b>: Viewer (read-only) on your assigned script subfolder only.",
            "<b>Gemini Enterprise</b>: Signed in via Google OAuth; ready to invoke shared GE agents under own licence.",
        ]

    tiles_html = f'<div class="tiles">{"".join(tiles)}</div>' if tiles else '<p class="muted" style="margin-top:12px">You are signed in as an Editor. Admin diagnostics and team rosters are restricted by RBAC.</p>'
    scope_html = f'<div class="scope-box"><b>Active Permission Scope ({esc(viewer.role_label)})</b><ul>{"".join(f"<li>{s}</li>" for s in scope_items)}</ul></div>'
    return page(
        "Home",
        viewer,
        f'<div class="paper"><h1>Maiya · Python + FastAPI Foundation</h1>'
        f'<p class="muted">Single-container Cloud Run BFF with 3-tier RBAC, direct Feishu API integration, team-scoped Shared Drive isolation, and stateless Gemini Enterprise session support.</p>'
        f"{tiles_html}{scope_html}</div>",
        home=True,
        team_name=team_name,
    )


def people_page(
    viewer: Viewer,
    people_list: list[dict[str, Any]],
    teams_list: list[dict[str, Any]],
    message: str = "",
) -> str:
    team_map = {t["id"]: t.get("name", t["id"]) for t in teams_list}
    is_admin = viewer.role == ROLE_ADMIN
    role_order = {ROLE_ADMIN: 0, ROLE_LEADER: 1, ROLE_EDITOR: 2}
    sorted_people = sorted(people_list, key=lambda x: (role_order.get(x.get("role", ROLE_EDITOR), 2), x.get("team_id", ""), x.get("email", "")))

    team_options = ['<option value="">— No team —</option>'] + [
        f'<option value="{esc(t["id"])}">{esc(t.get("name", t["id"]))} ({esc(t["id"])})</option>'
        for t in sorted(teams_list, key=lambda x: x["id"])
    ]

    rows = []
    for p in sorted_people:
        email = p["email"]
        is_self = email == viewer.email
        role = p.get("role", ROLE_EDITOR)
        tid = p.get("team_id", "")
        status = "Switched off" if p.get("active") is False else ("Active" if p.get("lastSignIn") else "Not signed in yet")
        actions = ""
        if is_admin and not is_self:
            enc_email = quote(email, safe="")
            if p.get("active") is False:
                actions = (
                    f'<form method="post" action="/people/{enc_email}/on" style="display:inline"><button class="btn">Turn back on</button></form> '
                    f'<form method="post" action="/people/{enc_email}/delete" style="display:inline"><button class="btn">Delete</button></form>'
                )
            else:
                # Inline role/team update + switch off
                r_opts = "".join(
                    f'<option value="{r}"{" selected" if r == role else ""}>{ROLE_LABELS[r]}</option>'
                    for r in (ROLE_EDITOR, ROLE_LEADER, ROLE_ADMIN)
                )
                t_opts = f'<option value=""{" selected" if not tid else ""}>—</option>' + "".join(
                    f'<option value="{esc(t["id"])}"{" selected" if t["id"] == tid else ""}>{esc(t.get("name", t["id"]))}</option>'
                    for t in sorted(teams_list, key=lambda x: x["id"])
                )
                actions = (
                    f'<form method="post" action="/people/{enc_email}/update" style="display:inline-flex;gap:4px;align-items:center">'
                    f'<select name="role" style="width:auto;padding:4px 6px;font-size:12px">{r_opts}</select>'
                    f'<select name="team_id" style="width:auto;padding:4px 6px;font-size:12px">{t_opts}</select>'
                    f'<button class="btn" style="padding:4px 8px">Save</button></form> '
                    f'<form method="post" action="/people/{enc_email}/off" style="display:inline"><button class="btn" style="padding:4px 8px">Switch off</button></form>'
                )
        rows.append(
            f"<tr><td>{esc(p.get('name') or '—')}</td><td>{esc(email)}</td>"
            f"<td>{esc(ROLE_LABELS.get(role, 'Editor'))}</td>"
            f"<td>{esc(team_map.get(tid, tid or '—'))}</td>"
            f"<td>{esc(status)}</td>"
            f"{('<td>' + actions + '</td>') if is_admin else ''}</tr>"
        )

    alert = f'<div class="alertbox">{esc(message)}</div>' if message else ""
    admin_forms = ""
    if is_admin:
        team_rows = "".join(
            f'<tr><td><code>{esc(t["id"])}</code></td><td>{esc(t.get("name", ""))}</td>'
            f'<td><code>Maiya Records/Group_{esc(t["id"])}/</code></td>'
            f'<td><form method="post" action="/teams/{quote(t["id"], safe="")}/delete" style="display:inline"><button class="btn" style="padding:4px 8px">Delete</button></form></td></tr>'
            for t in sorted(teams_list, key=lambda x: x["id"])
        )
        admin_forms = (
            '<h2 style="margin-top:22px">Teams (Groups)</h2>'
            '<p class="muted">Teams scope both Editor Leader visibility in Firestore and Group subfolders in Google Shared Drive.</p>'
            '<form method="post" action="/teams" style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin-bottom:14px">'
            '<div style="flex:1 1 160px"><label class="field" for="team_id">Team ID</label><input id="team_id" name="team_id" type="text" required placeholder="e.g. team-c"></div>'
            '<div style="flex:2 1 240px"><label class="field" for="team_name">Team Name</label><input id="team_name" name="team_name" type="text" required placeholder="e.g. 东南亚三组"></div>'
            '<button class="btn primary" style="margin-bottom:2px">Create Team</button></form>'
            f'<table><thead><tr><th>Team ID</th><th>Name</th><th>Shared Drive Folder</th><th>Actions</th></tr></thead><tbody>{team_rows or "<tr><td colspan=4 class=muted>No teams yet.</td></tr>"}</tbody></table>'
            '<h2 style="margin-top:26px">Add a Person</h2>'
            '<form method="post" action="/people" style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">'
            '<div style="flex:2 1 240px"><label class="field" for="email">Email</label><input id="email" name="email" type="email" required placeholder="name@yourcompany.com"></div>'
            '<div style="flex:1 1 150px"><label class="field" for="role">Role</label><select id="role" name="role">'
            '<option value="editor">Editor</option><option value="editor_leader">Editor Leader</option><option value="admin">Admin</option></select></div>'
            f'<div style="flex:1 1 170px"><label class="field" for="p_team">Team</label><select id="p_team" name="team_id">{"".join(team_options)}</select></div>'
            '<button class="btn primary" style="margin-bottom:2px">Add</button></form>'
            '<p class="muted">Each user also needs a Google Workspace account and a Gemini Enterprise licence.</p>'
        )

    heading = "People & Teams" if is_admin else f"My Team Members ({team_map.get(viewer.team_id, viewer.team_id)})"
    subtitle = (
        "Admin only: manage teams, 3-tier roles (Admin / Editor Leader / Editor), and account status."
        if is_admin
        else "Editor Leader view: read-only roster filtered strictly to your assigned team."
    )
    th_actions = "<th>Actions</th>" if is_admin else ""
    return page(
        "People",
        viewer,
        f'<div class="paper"><h1>{esc(heading)}</h1><p class="muted">{esc(subtitle)}</p>{alert}{admin_forms}'
        f'<h2 style="margin-top:26px">{"Everyone" if is_admin else "Team Roster"}</h2>'
        f"<table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Team</th><th>Status</th>{th_actions}</tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table></div>',
        team_name=team_map.get(viewer.team_id, ""),
    )


MARK = {True: ("yes", "✓ Working"), False: ("no", "✗ Not working"), "warn": ("warn", "! Look at this")}
BG = {"ok": ("yes", "✓ Working"), "bad": ("no", "✗ Not working"), "running": ("warn", "… Running"), "none": ("warn", "Not run yet")}


def checks_page(
    viewer: Viewer,
    *,
    about: list[tuple[str, str]],
    results: list[dict[str, Any]] | None,
    doc_url: str,
    background: dict[str, Any],
    seconds: float,
    marker: str,
    team_name: str = "",
) -> str:
    facts = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in about)
    table_html = ""
    if results is not None:
        failing = sum(1 for r in results if r.get("ok") is not True)
        summary_cls = "bad" if failing else "ok"
        summary_txt = f"{failing} of {len(results)} need attention." if failing else f"All {len(results)} checks passed."
        rows = []
        for r in results:
            cls, label = MARK.get(r.get("ok"), MARK[False])
            rows.append(
                f"<tr><td>{esc(r['name'])}</td><td class=\"check {cls}\">{label}</td>"
                f"<td>{esc(r.get('detail', ''))}</td><td>{esc(r.get('fix', ''))}</td></tr>"
            )
        table_html = (
            f'<h2 style="margin-top:26px">Results</h2>'
            f'<p class="{summary_cls}" style="margin-top:-4px"><b>{summary_txt}</b></p>'
            f'<table><thead><tr><th>Check</th><th>Result</th><th>What happened</th><th>How to fix it</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>'
        )
    bcls, blabel = BG.get(background.get("state", "none"), BG["none"])
    bfix = f' <span class="bad">{esc(background["fix"])}</span>' if background.get("fix") else ""
    return page(
        "Plumbing checks",
        viewer,
        f'<div class="paper"><h1>Plumbing checks</h1>'
        f'<p class="muted">Admin only. Verifies Firestore, team-scoped Shared Drive, direct Feishu API, Google OAuth, all 3 Gemini Enterprise agents (with stateless session verification), and background CPU keepalive.</p>'
        f'<h2 style="margin-top:22px">This copy</h2><dl class="facts">{facts}</dl>'
        f'<h2 style="margin-top:26px">Run the checks</h2>'
        f'<form method="post" action="/checks" id="checks">'
        f'<label class="field" for="docUrl">A Feishu test doc (optional)</label>'
        f'<input id="docUrl" name="docUrl" type="url" value="{esc(doc_url)}" placeholder="https://….feishu.cn/docx/…">'
        f'<p class="muted">Use a doc shared with the Feishu app (edit access) containing one paragraph starting with {esc(marker)}.</p>'
        f'<div class="row" style="margin-top:12px"><button class="btn primary" id="run">Run checks</button></div>'
        f"</form>{table_html}"
        f'<h2 style="margin-top:26px">Background work</h2>'
        f'<p class="muted">Verifies Cloud Run keeps CPU allocated for {int(seconds)} seconds after an HTTP response finishes.</p>'
        f'<p><span class="check {bcls}">{blabel}</span> {esc(background.get("text", ""))}{bfix}</p>'
        f'<form method="post" action="/checks/background"><button class="btn">Start the background test</button></form></div>',
        script="document.getElementById('checks').addEventListener('submit',()=>{const b=document.getElementById('run');setTimeout(()=>{b.disabled=true;b.textContent='Checking…';},0);});",
        team_name=team_name,
    )
