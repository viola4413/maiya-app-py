"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class AppConfig:
    local: bool
    base_url: str
    test_url: str
    version: str
    session_secret: str
    admin_email: str
    port: int = 8080
    background_seconds: float | None = None
    # Cloud-only settings
    ge_project: str = ""
    ge_location: str = "global"
    ge_app: str = ""
    ge_reader_agent: str = ""
    ge_localizer_agent: str = ""
    ge_editing_agent: str = ""
    firestore_project: str = ""
    firestore_database: str = "(default)"
    drive_folder_id: str = ""
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_base: str = "https://open.feishu.cn"
    google_client_id: str = ""
    google_client_secret: str = ""


def _need(env: dict[str, str], name: str) -> str:
    val = env.get(name, "").strip()
    if not val:
        print(f"Missing setting {name} (see README.md / SETUP.md).", file=sys.stderr)
        raise SystemExit(2)
    return val


def load_config(env: dict[str, str] | None = None, argv: list[str] | None = None) -> AppConfig:
    e = dict(os.environ if env is None else env)
    args = sys.argv[1:] if argv is None else argv
    local = e.get("MAIYA_MODE", "").lower() == "local" or "--local" in args
    port = int(e.get("PORT", "8080"))
    bg_raw = e.get("BACKGROUND_SECONDS", "").strip()
    bg_seconds = float(bg_raw) if bg_raw else None

    if local:
        return AppConfig(
            local=True,
            base_url=e.get("BASE_URL", f"http://localhost:{port}").rstrip("/"),
            test_url=e.get("TEST_URL", "").rstrip("/"),
            version="Local test (Python + FastAPI)",
            session_secret=e.get("SESSION_SECRET", "local-only-secret"),
            admin_email=e.get("ADMIN_EMAIL", "admin@example.com").strip().lower(),
            port=port,
            background_seconds=bg_seconds,
        )

    ge_project = _need(e, "GE_PROJECT")
    return AppConfig(
        local=False,
        base_url=_need(e, "BASE_URL").rstrip("/"),
        test_url=e.get("TEST_URL", "").strip().rstrip("/"),
        version=e.get("K_REVISION", "Unknown"),
        session_secret=_need(e, "SESSION_SECRET"),
        admin_email=_need(e, "ADMIN_EMAIL").lower(),
        port=port,
        background_seconds=bg_seconds,
        ge_project=ge_project,
        ge_location=e.get("GE_LOCATION", "global").strip() or "global",
        ge_app=_need(e, "GE_APP"),
        ge_reader_agent=_need(e, "GE_READER_AGENT"),
        ge_localizer_agent=_need(e, "GE_LOCALIZER_AGENT"),
        ge_editing_agent=_need(e, "GE_EDITING_AGENT"),
        firestore_project=e.get("FIRESTORE_PROJECT", "").strip() or ge_project,
        firestore_database=e.get("FIRESTORE_DATABASE", "(default)").strip() or "(default)",
        drive_folder_id=_need(e, "DRIVE_FOLDER_ID"),
        feishu_app_id=_need(e, "FEISHU_APP_ID"),
        feishu_app_secret=_need(e, "FEISHU_APP_SECRET"),
        feishu_base=e.get("FEISHU_BASE", "https://open.feishu.cn").strip().rstrip("/"),
        google_client_id=_need(e, "GOOGLE_CLIENT_ID"),
        google_client_secret=_need(e, "GOOGLE_CLIENT_SECRET"),
    )
