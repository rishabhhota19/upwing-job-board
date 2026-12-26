"""Settings, masked secret management, OAuth 2.0 / Service Account upload, and live Gemini probe."""

from __future__ import annotations

import json
import secrets
import time
from typing import Dict, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from google_auth_oauthlib.flow import Flow
from pydantic import BaseModel

from ..config import (
    OAUTH_REDIRECT_URI,
    get_oauth_client_path,
    get_oauth_token_path,
    get_secret_status,
    get_service_account_default_path,
    update_local_env,
)
from ..llm.model_probe import load_model_policy, run_live_model_probe
from ..llm.model_router import model_router

router = APIRouter(prefix="/api/settings", tags=["settings"])

OAUTH_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# Ephemeral CSRF state + PKCE verifier cache (10 min TTL)
_PENDING_OAUTH: Dict[str, tuple[float, Optional[str]]] = {}


class KeysUpdatePayload(BaseModel):
    gemini_api_key: Optional[str] = None
    serpapi_api_key: Optional[str] = None
    google_sheet_id: Optional[str] = None
    google_service_account_json_path: Optional[str] = None


@router.get("/status")
def settings_status():
    return {
        **get_secret_status(),
        "model_policy": load_model_policy(),
        "model_cooldowns_sec": model_router.status(),
    }


@router.post("/keys")
def update_keys(payload: KeysUpdatePayload):
    updates = {}
    if payload.gemini_api_key is not None and payload.gemini_api_key.strip():
        updates["GEMINI_API_KEY"] = payload.gemini_api_key.strip()
    if payload.serpapi_api_key is not None and payload.serpapi_api_key.strip():
        updates["SERPAPI_API_KEY"] = payload.serpapi_api_key.strip()
    if payload.google_sheet_id is not None and payload.google_sheet_id.strip():
        raw = payload.google_sheet_id.strip()
        if "/spreadsheets/d/" in raw:
            raw = raw.split("/spreadsheets/d/", 1)[1].split("/", 1)[0]
        updates["GOOGLE_SHEET_ID"] = raw
    if payload.google_service_account_json_path is not None and payload.google_service_account_json_path.strip():
        updates["GOOGLE_SERVICE_ACCOUNT_JSON"] = payload.google_service_account_json_path.strip()

    if updates:
        update_local_env(updates)
    return {"ok": True, "status": get_secret_status()}


@router.post("/service-account")
@router.post("/google-credentials")
async def upload_google_credentials(file: UploadFile = File(...)):
    """Accepts EITHER a Google OAuth 2.0 Client JSON (web/installed) OR a Service Account JSON."""
    raw = await file.read()
    if len(raw) > 100 * 1024:
        raise HTTPException(status_code=413, detail="Credential JSON too large.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON file.")
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object.")

    # Auto-detect OAuth 2.0 Client (web or installed)
    if "web" in parsed or "installed" in parsed:
        kind = "web" if "web" in parsed else "installed"
        cfg = parsed[kind]
        if not isinstance(cfg, dict) or not cfg.get("client_id") or not cfg.get("client_secret"):
            raise HTTPException(status_code=400, detail=f"OAuth '{kind}' JSON missing client_id or client_secret.")
        dest = get_oauth_client_path()
        dest.write_bytes(raw)
        # Clear any stale token when replacing the client JSON
        tok_p = get_oauth_token_path()
        if tok_p.exists():
            tok_p.unlink()
        return {
            "ok": True,
            "kind": f"oauth_{kind}",
            "redirect_uri": OAUTH_REDIRECT_URI,
            "message": f"OAuth ({kind}) client saved! Click 'Connect Google Account' to authorize Sheets access.",
            "status": get_secret_status(),
        }

    # Otherwise check Service Account JSON
    if parsed.get("type") == "service_account" and parsed.get("client_email"):
        dest = get_service_account_default_path()
        dest.write_bytes(raw)
        update_local_env({"GOOGLE_SERVICE_ACCOUNT_JSON": str(dest)})
        return {
            "ok": True,
            "kind": "service_account",
            "client_email": parsed.get("client_email"),
            "message": f"Service Account saved! Share your Google Sheet as Editor with {parsed.get('client_email')}.",
            "status": get_secret_status(),
        }

    raise HTTPException(
        status_code=400,
        detail="Unrecognized Google credential JSON. Upload an OAuth 2.0 Client JSON ('web'/'installed') or a Service Account JSON ('type': 'service_account').",
    )


@router.get("/google/oauth/start")
def start_google_oauth():
    client_path = get_oauth_client_path()
    if not client_path.exists():
        raise HTTPException(status_code=400, detail="Upload your OAuth 2.0 client JSON first.")
    state = secrets.token_urlsafe(24)
    flow = Flow.from_client_secrets_file(
        str(client_path),
        scopes=OAUTH_SCOPES,
        redirect_uri=OAUTH_REDIRECT_URI,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    # Purge expired states and persist code_verifier if PKCE generated one
    now = time.time()
    for k in list(_PENDING_OAUTH.keys()):
        if now - _PENDING_OAUTH[k][0] > 600:
            _PENDING_OAUTH.pop(k, None)
    _PENDING_OAUTH[state] = (now, getattr(flow, "code_verifier", None))
    return {"ok": True, "auth_url": auth_url, "redirect_uri": OAUTH_REDIRECT_URI}


@router.get("/google/oauth/callback")
def google_oauth_callback(code: Optional[str] = None, state: Optional[str] = None, error: Optional[str] = None):
    if error:
        return HTMLResponse(
            f"<h2>Google OAuth Failed</h2><p>{error}</p><p><a href='http://127.0.0.1:8765'>Return to UPwing</a></p>",
            status_code=400,
        )
    if not code or not state or state not in _PENDING_OAUTH:
        return HTMLResponse(
            "<h2>Invalid or Expired OAuth State</h2><p>Please retry 'Connect Google Account' inside UPwing.</p><p><a href='http://127.0.0.1:8765'>Return to UPwing</a></p>",
            status_code=400,
        )
    _, code_verifier = _PENDING_OAUTH.pop(state)
    client_path = get_oauth_client_path()
    flow = Flow.from_client_secrets_file(
        str(client_path),
        scopes=OAUTH_SCOPES,
        redirect_uri=OAUTH_REDIRECT_URI,
        state=state,
    )
    if code_verifier:
        flow.code_verifier = code_verifier
    try:
        flow.fetch_token(code=code)
    except Exception as e:
        return HTMLResponse(
            f"<h2>Token Exchange Failed</h2><p>{type(e).__name__}: {str(e)[:250]}</p><p><a href='http://127.0.0.1:8765'>Return to UPwing</a></p>",
            status_code=400,
        )
    creds = flow.credentials
    get_oauth_token_path().write_text(creds.to_json(), encoding="utf-8")
    return HTMLResponse(
        """
        <!doctype html><html><body style="font-family:system-ui;padding:40px;text-align:center;background:#f4f6fa;">
          <div style="max-width:460px;margin:0 auto;background:#fff;padding:32px;border-radius:16px;border:1px solid #d1fae5;">
            <h2 style="color:#065f46;margin-top:0;">Google Sheets Connected!</h2>
            <p style="color:#475569;font-size:14px;">Your OAuth token is saved locally outside OneDrive. You can close this tab and return to UPwing.</p>
            <a href="http://127.0.0.1:8765" style="display:inline-block;margin-top:12px;padding:10px 18px;background:#4f46e5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600;font-size:13px;">Back to UPwing</a>
          </div>
        </body></html>
        """
    )


@router.post("/google/oauth/disconnect")
def disconnect_google_oauth():
    tok_p = get_oauth_token_path()
    if tok_p.exists():
        tok_p.unlink()
    return {"ok": True, "status": get_secret_status()}


@router.post("/probe-models")
def probe_models():
    policy = run_live_model_probe(max_candidates=8)
    return policy
