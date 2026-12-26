"""FastAPI entrypoint for UPwing local autonomous Job Search & Apply Board."""

from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .agents.runtime import register_all_agents
from .api import routes_auth, routes_jobs, routes_misc, routes_profile, routes_runs, routes_settings
from .config import APP_VERSION, ensure_dirs, get_allowed_hosts, get_or_create_csrf_token, get_secret, is_showcase_mode
from .db import get_conn, init_db
from .demo_seed import seed_demo_data
from .llm.model_probe import load_model_policy, run_live_model_probe
from .memory.store import sync_preferences_markdown

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    init_db()
    register_all_agents()
    sync_preferences_markdown()
    if is_showcase_mode():
        with get_conn() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        if cnt == 0:
            seed_demo_data()
    # Auto-probe live Gemini models in background if GEMINI_API_KEY is configured and policy file is missing
    if get_secret("GEMINI_API_KEY") and not load_model_policy():
        import threading
        threading.Thread(target=run_live_model_probe, kwargs={"max_candidates": 6}, daemon=True, name="auto-model-probe").start()
    yield


app = FastAPI(title="UPwing Job Search & Apply Board", version=APP_VERSION, lifespan=lifespan)

# Strict loopback-only CORS (zero cloud origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8765", "http://localhost:8765", "http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def loopback_and_security_headers(request: Request, call_next):
    host = (request.headers.get("host") or "").split(":", 1)[0].lower()
    allowed_hosts = get_allowed_hosts()
    if not is_showcase_mode() and host and host not in allowed_hosts:
        return JSONResponse(status_code=403, content={"detail": "Loopback access only."})
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not is_showcase_mode():
        origin = request.headers.get("origin")
        if origin and not any(origin.startswith(p) for p in ("http://127.0.0.1", "http://localhost")):
            return JSONResponse(status_code=403, content={"detail": "Cross-origin mutation blocked."})

    # Password access gate for all protected /api/* routes (never exposes data before unlock!)
    path = request.url.path
    public_api = (
        "/api/health",
        "/api/auth/status",
        "/api/auth/unlock",
        "/api/auth/logout",
        "/api/auth/request-access",
    )
    if path.startswith("/api/") and path not in public_api and not routes_auth.is_request_authenticated(request):
        return JSONResponse(status_code=401, content={"detail": "Access password required."})

    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@app.get("/api/health")
def health():
    pw_ok = shutil.which("python") is not None
    try:
        import playwright  # noqa: F401
        pw_ok = True
    except Exception:
        pw_ok = False
    policy = load_model_policy()
    return {
        "ok": True,
        "version": APP_VERSION,
        "db_ok": True,
        "playwright_ok": pw_ok,
        "showcase_mode": is_showcase_mode(),
        "model_policy_ready": bool(policy and policy.get("primary_model")),
        "csrf_token": get_or_create_csrf_token(),
    }


app.include_router(routes_auth.router)
app.include_router(routes_profile.router)
app.include_router(routes_settings.router)
app.include_router(routes_runs.router)
app.include_router(routes_jobs.router)
app.include_router(routes_misc.router)


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if STATIC_DIR.exists():
        candidate = (STATIC_DIR / full_path).resolve()
        if full_path and str(candidate).startswith(str(STATIC_DIR.resolve())) and candidate.is_file():
            return FileResponse(str(candidate))
        idx = STATIC_DIR / "index.html"
        if idx.exists():
            return FileResponse(str(idx))
    return HTMLResponse(
        "<h1>UPwing Backend Running</h1><p>Build the frontend (`npm run build` in <code>frontend/</code>) to serve the dashboard here.</p>"
    )
