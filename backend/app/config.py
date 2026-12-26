"""Local configuration, safe secret loading, and directory layout.

All secrets, SQLite databases, checkpoints, evicted workspaces, and exports
default to %LOCALAPPDATA%\\UPwing (outside OneDrive and git).
Never print, log, or echo raw secret values.
"""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path
from typing import Dict

from dotenv import dotenv_values

APP_VERSION = "1.0.0"
HOST = "127.0.0.1"
PORT = 8765


def is_showcase_mode() -> bool:
    return os.environ.get("SHOWCASE_MODE", "").strip().lower() in ("1", "true", "yes")


def get_allowed_hosts() -> set[str]:
    hosts = {"127.0.0.1", "localhost", "testserver"}
    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
    if render_host:
        hosts.add(render_host)
    extra = os.environ.get("ALLOWED_HOSTS", "")
    for h in extra.split(","):
        hl = h.strip().lower().split(":", 1)[0]
        if hl:
            hosts.add(hl)
    return hosts


def get_data_dir() -> Path:
    override = os.environ.get("UPWING_DATA_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "UPwing"
    else:
        base = Path.home() / ".upwing"
    base.mkdir(parents=True, exist_ok=True)
    return base


def ensure_dirs() -> Dict[str, Path]:
    data_dir = get_data_dir()
    dirs = {
        "data": data_dir,
        "secrets": data_dir / "secrets",
        "workspace": data_dir / "workspace",
        "exports": data_dir / "exports",
        "logs": data_dir / "logs",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def get_secrets_env_path() -> Path:
    return ensure_dirs()["secrets"] / ".env"


def get_service_account_default_path() -> Path:
    return ensure_dirs()["secrets"] / "service-account.json"


def get_oauth_client_path() -> Path:
    return ensure_dirs()["secrets"] / "oauth-client.json"


def get_oauth_token_path() -> Path:
    return ensure_dirs()["secrets"] / "oauth-token.json"


OAUTH_REDIRECT_URI = f"http://{HOST}:{PORT}/api/settings/google/oauth/callback"


def get_app_db_path() -> Path:
    return ensure_dirs()["data"] / "app.db"


def get_langgraph_db_path() -> Path:
    return ensure_dirs()["data"] / "langgraph.db"


def get_model_policy_path() -> Path:
    return ensure_dirs()["data"] / "model_policy.json"


def get_xlsx_mirror_path() -> Path:
    return ensure_dirs()["exports"] / "job_board_mirror.xlsx"


def get_csrf_token_path() -> Path:
    return ensure_dirs()["secrets"] / "session.token"


def get_or_create_csrf_token() -> str:
    env_tok = os.environ.get("UPWING_SESSION_TOKEN")
    if env_tok:
        return env_tok
    path = get_csrf_token_path()
    if path.exists():
        tok = path.read_text(encoding="utf-8").strip()
        if len(tok) >= 24:
            return tok
    tok = secrets.token_urlsafe(32)
    path.write_text(tok, encoding="utf-8")
    return tok


def load_local_env() -> Dict[str, str]:
    """Read key/value pairs from %LOCALAPPDATA%\\UPwing\\secrets\\.env without mutating os.environ."""
    env_path = get_secrets_env_path()
    if not env_path.exists():
        return {}
    raw = dotenv_values(env_path)
    return {k: str(v).strip() for k, v in raw.items() if k and v is not None and str(v).strip()}


def get_secret(name: str) -> str:
    """Resolve a secret explicitly: local secrets\\.env takes precedence over process env.

    CRITICAL: For GEMINI_API_KEY, this function NEVER falls back to GOOGLE_API_KEY,
    preventing the live-verified google-genai precedence shadowing bug.
    """
    local_vals = load_local_env()
    if name in local_vals and local_vals[name]:
        return local_vals[name]
    val = os.environ.get(name, "").strip()
    return val


def has_google_api_key_shadow() -> bool:
    """True if GOOGLE_API_KEY is set in the process environment alongside GEMINI_API_KEY."""
    g_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not g_key:
        return False
    # Warn whenever GOOGLE_API_KEY exists and differs from GEMINI_API_KEY (or even if equal, note precedence).
    return True


def update_local_env(updates: Dict[str, str | None]) -> None:
    """Atomically update keys inside secrets\\.env. Pass None or '' to clear a key."""
    env_path = get_secrets_env_path()
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            val = remaining.pop(key)
            if val is not None and str(val).strip():
                safe_val = str(val).strip().replace("\r", "").replace("\n", "")
                new_lines.append(f'{key}="{safe_val}"')
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        if val is not None and str(val).strip():
            safe_val = str(val).strip().replace("\r", "").replace("\n", "")
            new_lines.append(f'{key}="{safe_val}"')

    payload = "\n".join(new_lines) + ("\n" if new_lines else "")
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(env_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(tmp_name, env_path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass


def get_service_account_path() -> Path | None:
    configured = get_secret("GOOGLE_SERVICE_ACCOUNT_JSON")
    if configured:
        p = Path(configured)
        if p.exists() and p.is_file():
            return p
    default_p = get_service_account_default_path()
    if default_p.exists() and default_p.is_file():
        return default_p
    return None


def get_secret_status() -> Dict[str, object]:
    """Return masked readiness status — NEVER returns raw key material."""
    gemini_set = bool(get_secret("GEMINI_API_KEY"))
    serpapi_set = bool(get_secret("SERPAPI_API_KEY"))
    sa_path = get_service_account_path()
    sheet_id = get_secret("GOOGLE_SHEET_ID")
    oauth_client_p = get_oauth_client_path()
    oauth_token_p = get_oauth_token_path()

    oauth_client_type = None
    if oauth_client_p.exists():
        try:
            import json
            odata = json.loads(oauth_client_p.read_text(encoding="utf-8"))
            if isinstance(odata, dict):
                if "web" in odata:
                    oauth_client_type = "web"
                elif "installed" in odata:
                    oauth_client_type = "installed"
        except Exception:
            oauth_client_type = None

    oauth_connected = False
    if oauth_token_p.exists():
        try:
            import json
            tdata = json.loads(oauth_token_p.read_text(encoding="utf-8"))
            oauth_connected = isinstance(tdata, dict) and bool(tdata.get("refresh_token") or tdata.get("token"))
        except Exception:
            oauth_connected = False

    sa_client_email = None
    if sa_path:
        try:
            import json
            data = json.loads(sa_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("type") == "service_account":
                sa_client_email = data.get("client_email")
        except Exception:
            sa_client_email = None

    if oauth_connected:
        auth_mode = "oauth"
    elif sa_path and sa_client_email:
        auth_mode = "service_account"
    elif oauth_client_type:
        auth_mode = "oauth_pending"
    else:
        auth_mode = "none"

    return {
        "gemini_key": "SET" if gemini_set else "MISSING",
        "gemini_source": "secrets_env" if "GEMINI_API_KEY" in load_local_env() else ("process_env" if gemini_set else "none"),
        "google_api_key_shadow_warning": has_google_api_key_shadow(),
        "serpapi_key": "SET" if serpapi_set else "MISSING",
        "service_account_json": "SET" if sa_path else "MISSING",
        "service_account_email": sa_client_email,
        "oauth_client_json": "SET" if oauth_client_type else "MISSING",
        "oauth_client_type": oauth_client_type,
        "oauth_connected": oauth_connected,
        "oauth_redirect_uri": OAUTH_REDIRECT_URI,
        "google_auth_mode": auth_mode,
        "google_sheet_id": "SET" if sheet_id else "MISSING",
        "sheets_ready": bool(sheet_id and (oauth_connected or (sa_path and sa_client_email))),
        "secrets_dir": str(ensure_dirs()["secrets"]),
        "data_dir": str(ensure_dirs()["data"]),
        "xlsx_mirror_path": str(get_xlsx_mirror_path()),
    }
