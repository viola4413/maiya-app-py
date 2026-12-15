"""3-tier Role-Based Access Control (Admin / Editor Leader / Editor)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ROLE_ADMIN = "admin"
ROLE_LEADER = "editor_leader"
ROLE_EDITOR = "editor"
VALID_ROLES = (ROLE_ADMIN, ROLE_LEADER, ROLE_EDITOR)

ROLE_LABELS = {
    ROLE_ADMIN: "Admin",
    ROLE_LEADER: "Editor Leader",
    ROLE_EDITOR: "Editor",
}


@dataclass
class Viewer:
    email: str
    name: str
    role: str
    team_id: str = ""
    test_address: bool = False
    main_address: str = ""

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, "Editor")


def normalize_role(role: str | None) -> str:
    r = str(role or "").strip().lower()
    return r if r in VALID_ROLES else ROLE_EDITOR


def can_manage_people(viewer: Viewer) -> bool:
    """Only Admin can add/edit/disable/delete users and manage teams."""
    return viewer.role == ROLE_ADMIN


def can_view_people(viewer: Viewer) -> bool:
    """Admin sees all users; Editor Leader sees only their own team members."""
    return viewer.role in (ROLE_ADMIN, ROLE_LEADER)


def filter_visible_people(viewer: Viewer, people: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if viewer.role == ROLE_ADMIN:
        return people
    if viewer.role == ROLE_LEADER and viewer.team_id:
        return [p for p in people if p.get("team_id") == viewer.team_id]
    return []


def can_run_checks(viewer: Viewer) -> bool:
    """Only Admin can run infrastructure plumbing checks."""
    return viewer.role == ROLE_ADMIN


def can_access_project(viewer: Viewer, project: dict[str, Any]) -> bool:
    """Reusable project-level ACL guard for future /board and Feishu operations.

    - admin: all projects
    - editor_leader: all projects belonging to viewer.team_id
    - editor: only projects owned by or explicitly assigned to viewer.email
    """
    if viewer.role == ROLE_ADMIN:
        return True
    if viewer.role == ROLE_LEADER:
        return bool(viewer.team_id) and project.get("team_id") == viewer.team_id
    owner = str(project.get("owner_email") or "").lower()
    assigned = [str(e).lower() for e in (project.get("assigned_editors") or [])]
    return viewer.email == owner or viewer.email in assigned


def filter_visible_projects(viewer: Viewer, projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [p for p in projects if can_access_project(viewer, p)]
