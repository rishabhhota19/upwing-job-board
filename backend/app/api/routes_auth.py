"""Password access gate & quick-click 'Request Access' email notification API.

Security guarantees:
- Password read strictly from APP_ACCESS_PASSWORD env var (never hardcoded in git!).
- Constant-time HMAC/SHA-256 verification + signed HttpOnly cookie.
- Per-IP rate limiting on unlock attempts & access request submissions.
- Email delivery priority:
    1. Resend HTTPS API (RESEND_API_KEY) — best for Render Free (port 443 never blocked!)
    2. Gmail / SMTP SSL (SMTP_APP_PASSWORD + SMTP_USER/OWNER_EMAIL)
    3. Graceful fallback: persisted in SQLite `access_requests` + ready-to-send `mailto:` link
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import smtplib
import threading
import time
from collections import defaultdict
from email.message import EmailMessage
from typing import Dict, List, Literal, Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import get_secret, is_showcase_mode
from ..db import get_conn, utc_now_iso

router = APIRouter(prefix="/api/auth", tags=["auth"])

COOKIE_NAME = "upwing_access"
SESSION_TTL_SEC = 7 * 24 * 3600  # 7 days

_RATE_LOCK = threading.RLock()
_UNLOCK_FAILS: Dict[str, List[float]] = defaultdict(list)
_REQ_HITS: Dict[str, List[float]] = defaultdict(list)


def get_access_password() -> str:
    return get_secret("APP_ACCESS_PASSWORD")


def is_gate_enabled() -> bool:
    """Lock the app whenever APP_ACCESS_PASSWORD is set, or always when SHOWCASE_MODE=true."""
    return bool(get_access_password()) or is_showcase_mode()


def _signing_key() -> bytes:
    pw = get_access_password() or "unconfigured-showcase-gate"
    return hashlib.sha256(f"upwing-gate-v1|{pw}".encode("utf-8")).digest()


def make_session_token() -> str:
    exp = str(int(time.time()) + SESSION_TTL_SEC)
    sig = hmac.new(_signing_key(), exp.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_session_token(token: Optional[str]) -> bool:
    if not token or "." not in token or not get_access_password():
        return False
    exp_s, sig = token.split(".", 1)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = hmac.new(_signing_key(), exp_s.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def is_request_authenticated(request: Request) -> bool:
    if not is_gate_enabled():
        return True
    token = request.cookies.get(COOKIE_NAME)
    return verify_session_token(token)


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _prune_window(bucket: Dict[str, List[float]], ip: str, window_sec: float) -> List[float]:
    now = time.time()
    kept = [t for t in bucket[ip] if now - t < window_sec]
    bucket[ip] = kept
    return kept


def _send_email_notification(req_data: Dict[str, object]) -> tuple[bool, str]:
    owner = get_secret("OWNER_EMAIL") or "rishabhhota19@gmail.com"
    role_badge = "HR / RECRUITER" if req_data["is_hr"] else str(req_data["role_type"]).upper()
    subject = f"[UPwing Access Request] {role_badge} — {req_data['name']} @ {req_data['company']}"

    plain_body = (
        f"New access request for your live UPwing Job Search & Apply Board:\n\n"
        f"• Who:      {req_data['name']} ({req_data['role_type']})\n"
        f"• Is HR?:   {'YES' if req_data['is_hr'] else 'No'}\n"
        f"• Company:  {req_data['company']}\n"
        f"• Email:    {req_data['email']}\n"
        f"• Reason:   {req_data['reason']}\n"
        f"• Note:     {req_data['note'] or '(none)'}\n"
        f"• Time UTC: {req_data['created_at']}\n\n"
        f"Reply directly to {req_data['email']} if you'd like to share your access password."
    )

    html_body = f"""
    <div style="font-family:system-ui,-apple-system,sans-serif;max-width:520px;margin:0 auto;border:1px solid #e2e8f0;border-radius:14px;overflow:hidden;">
      <div style="background:#0B1120;color:#fff;padding:18px 22px;">
        <div style="font-size:11px;letter-spacing:0.8px;color:#34D399;font-weight:700;">UPWING ACCESS REQUEST</div>
        <h2 style="margin:6px 0 0;font-size:18px;">{html.escape(str(req_data['name']))} — {html.escape(str(req_data['company']))}</h2>
      </div>
      <div style="padding:20px 22px;font-size:14px;color:#1e293b;line-height:1.6;">
        <p style="margin:0 0 8px;"><strong>Role:</strong> {html.escape(str(req_data['role_type']))} {'<span style="background:#d1fae5;color:#065f46;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;margin-left:6px;">HR / RECRUITER</span>' if req_data['is_hr'] else ''}</p>
        <p style="margin:0 0 8px;"><strong>Company hiring for:</strong> {html.escape(str(req_data['company']))}</p>
        <p style="margin:0 0 8px;"><strong>Reply email:</strong> <a href="mailto:{html.escape(str(req_data['email']))}">{html.escape(str(req_data['email']))}</a></p>
        <p style="margin:0 0 8px;"><strong>Reason:</strong> {html.escape(str(req_data['reason']))}</p>
        <p style="margin:0 0 12px;"><strong>Note:</strong> {html.escape(str(req_data['note'] or '(none)'))}</p>
        <p style="margin:0;font-size:12px;color:#64748b;">Sent UTC: {html.escape(str(req_data['created_at']))}</p>
      </div>
    </div>
    """

    # 1. Preferred on Render Free: Resend HTTPS API (port 443)
    resend_key = get_secret("RESEND_API_KEY")
    if resend_key:
        try:
            sender = get_secret("RESEND_FROM") or "UPwing Access Gate <onboarding@resend.dev>"
            r = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                json={
                    "from": sender,
                    "to": [owner],
                    "reply_to": str(req_data["email"]),
                    "subject": subject,
                    "text": plain_body,
                    "html": html_body,
                },
                timeout=12.0,
            )
            if r.status_code in (200, 201):
                return True, "resend"
        except Exception:
            pass

    # 2. Optional: Gmail / SMTP SSL with App Password
    smtp_pass = get_secret("SMTP_APP_PASSWORD").replace(" ", "")
    if smtp_pass:
        smtp_user = get_secret("SMTP_USER") or owner
        smtp_host = get_secret("SMTP_HOST") or "smtp.gmail.com"
        smtp_port = int(get_secret("SMTP_PORT") or "465")
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = smtp_user
            msg["To"] = owner
            msg["Reply-To"] = str(req_data["email"])
            msg.set_content(plain_body)
            msg.add_alternative(html_body, subtype="html")
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=12) as srv:
                srv.login(smtp_user, smtp_pass)
                srv.send_message(msg)
            return True, "smtp"
        except Exception:
            pass

    return False, "stored_only"


def _build_mailto_url(req_data: Dict[str, object]) -> str:
    owner = get_secret("OWNER_EMAIL") or "rishabhhota19@gmail.com"
    subject = f"UPwing Access Request — {req_data['name']} ({req_data['company']})"
    body = (
        f"Hi Rishabh,\n\n"
        f"I'd like access to your live UPwing Job Search & Apply Board.\n\n"
        f"Who I am: {req_data['role_type']} ({'HR / Recruiter' if req_data['is_hr'] else 'Not HR'})\n"
        f"Company: {req_data['company']}\n"
        f"My Email: {req_data['email']}\n"
        f"Reason: {req_data['reason']}\n"
        f"Note: {req_data['note'] or '-'}\n\n"
        f"Thanks,\n{req_data['name']}"
    )
    return f"mailto:{owner}?subject={quote(subject)}&body={quote(body)}"


class UnlockPayload(BaseModel):
    password: str = Field(..., min_length=1, max_length=200)


class AccessRequestPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=120)
    company: str = Field(..., min_length=1, max_length=100)
    role_type: Literal["Recruiter / HR", "Hiring Manager", "Founder / CTO", "Engineer / Peer", "Other"]
    reason: str = Field(..., min_length=2, max_length=160)
    note: str = Field(default="", max_length=300)


@router.get("/status")
def auth_status(request: Request):
    enabled = is_gate_enabled()
    configured = bool(get_access_password())
    authed = is_request_authenticated(request)
    mailer_ready = bool(get_secret("RESEND_API_KEY") or get_secret("SMTP_APP_PASSWORD"))
    return {
        "gate_enabled": enabled,
        "password_configured": configured,
        "authenticated": authed,
        "mailer_ready": mailer_ready,
        "owner_email_hint": (get_secret("OWNER_EMAIL") or "rishabhhota19@gmail.com"),
    }


@router.post("/unlock")
def unlock(payload: UnlockPayload, request: Request, response: Response):
    if not is_gate_enabled():
        return {"ok": True, "authenticated": True}
    pw = get_access_password()
    if not pw:
        raise HTTPException(
            status_code=503,
            detail="Access password isn't configured yet by the owner. Use 'Request Access' below.",
        )

    ip = _client_ip(request)
    with _RATE_LOCK:
        fails = _prune_window(_UNLOCK_FAILS, ip, 600.0)
        if len(fails) >= 10:
            raise HTTPException(status_code=429, detail="Too many failed attempts. Please wait 10 minutes or click 'Request Access'.")

    ok = hmac.compare_digest(
        hashlib.sha256(payload.password.encode("utf-8")).digest(),
        hashlib.sha256(pw.encode("utf-8")).digest(),
    )
    if not ok:
        with _RATE_LOCK:
            _UNLOCK_FAILS[ip].append(time.time())
        raise HTTPException(status_code=401, detail="Incorrect access password. Click 'Request Access' if you need one.")

    with _RATE_LOCK:
        _UNLOCK_FAILS.pop(ip, None)

    token = make_session_token()
    is_https = request.headers.get("x-forwarded-proto", "").lower() == "https" or request.url.scheme == "https"
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    return {"ok": True, "authenticated": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True, "authenticated": False}


@router.post("/request-access")
def request_access(payload: AccessRequestPayload, request: Request):
    ip = _client_ip(request)
    with _RATE_LOCK:
        hits = _prune_window(_REQ_HITS, ip, 3600.0)
        if len(hits) >= 5:
            raise HTTPException(status_code=429, detail="Too many requests sent recently. Please try again later.")
        _REQ_HITS[ip].append(time.time())

    if "@" not in payload.email or "." not in payload.email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address so Rishabh can reply.")

    now = utc_now_iso()
    is_hr = payload.role_type == "Recruiter / HR"
    req_data = {
        "name": payload.name.strip(),
        "email": payload.email.strip(),
        "company": payload.company.strip(),
        "role_type": payload.role_type,
        "is_hr": is_hr,
        "reason": payload.reason.strip(),
        "note": payload.note.strip(),
        "created_at": now,
    }

    sent, channel = _send_email_notification(req_data)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO access_requests(name, email, company, role_type, is_hr, reason, note, email_sent, delivery_channel, client_ip, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                req_data["name"],
                req_data["email"],
                req_data["company"],
                req_data["role_type"],
                1 if is_hr else 0,
                req_data["reason"],
                req_data["note"],
                1 if sent else 0,
                channel,
                ip[:64],
                now,
            ),
        )

    return {
        "ok": True,
        "email_sent": sent,
        "channel": channel,
        "mailto_url": _build_mailto_url(req_data),
        "message": (
            "Request emailed to Rishabh! He'll reply to your email with the access password shortly."
            if sent
            else "Request saved! Click 'Open Email App' below to send it directly to Rishabh."
        ),
    }


@router.get("/access-requests")
def list_access_requests(request: Request):
    """Protected endpoint so only the authenticated owner can inspect logged access requests."""
    if not is_request_authenticated(request):
        raise HTTPException(status_code=401, detail="Authentication required.")
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT request_id, name, email, company, role_type, is_hr, reason, note, email_sent, delivery_channel, created_at "
            "FROM access_requests ORDER BY request_id DESC LIMIT 50"
        ).fetchall()
    return {"items": [{**dict(r), "is_hr": bool(r["is_hr"]), "email_sent": bool(r["email_sent"])} for r in rows]}
