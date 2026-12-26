"""Comprehensive unit & integration test suite for UPwing Job Search & Apply Board."""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """Redirect UPWING_DATA_DIR into a temporary directory so real user state is untouched."""
    data_dir = tmp_path / "upwing_data"
    monkeypatch.setenv("UPWING_DATA_DIR", str(data_dir))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    # Reset DB init cache for fresh temp path
    from app import db
    db._INITIALIZED_PATHS.clear()
    db.init_db()
    yield data_dir
    db._INITIALIZED_PATHS.clear()


def test_pii_redactor_strips_private_fields_and_preserves_years():
    from app.privacy.pii_redactor import assert_no_pii, redact_text, scan_for_pii

    sample = (
        "Jane Doe\n"
        "Email: jane.doe@example.com | Phone: +91 98765 43210\n"
        "Flat 12B, HSR Layout, Bengaluru 560102\n"
        "Current CTC: 18 LPA | Expected CTC: 24 LPA\n"
        "Experience: 2022 - 2025 Built Python, LangGraph, RAG systems.\n"
        "Key: AIzaSyDUMMYKEYVALUE1234567890ABCDEFG\n"
    )
    redacted, counts = redact_text(sample)
    assert "jane.doe@example.com" not in redacted
    assert "98765 43210" not in redacted
    assert "560102" not in redacted
    assert "18 LPA" not in redacted
    assert "24 LPA" not in redacted
    assert "AIzaSy" not in redacted
    assert "2022 - 2025" in redacted
    assert "LangGraph" in redacted
    assert counts["emails_removed"] == 1
    assert counts["phones_removed"] == 1
    assert counts["secrets_removed"] == 1
    assert scan_for_pii(redacted) == []
    assert_no_pii(redacted)
    # Canonical Naukri job IDs, URL slugs, and adjacent year ranges must NOT trigger phone_detected!
    assert scan_for_pii('{"job_id": "naukri:251226009099"}') == []
    assert scan_for_pii('{"url": "https://www.naukri.com/job-listings-ai-engineer-231226030918"}') == []
    assert scan_for_pii('{"bullets": ["2021-2022 2023-2024"]}') == []
    assert scan_for_pii("Call +91 98765 43210") == ["phone_detected"]


def test_resume_parser_tex_and_docx():
    from app.privacy.resume_parser import parse_resume

    tex = rb"""
    \documentclass{article}
    \begin{document}
    \textbf{Alex Dev} \\ alex@test.org \\ +91-9123456789
    \section{Skills}
    Python, FastAPI, LangChain, LangGraph, RAG, Docker, PostgreSQL
    \section{Experience}
    \resumeItem{Built multi-agent RAG pipeline in Python and LangGraph with FastAPI.}
    \end{document}
    """
    res_tex = parse_resume("cv.tex", tex)
    assert res_tex["resume_sanitized_json"]["pii_redacted"] is True
    assert "alex@test.org" not in res_tex["resume_sanitized_json"]["sanitized_text"]
    assert "LangGraph" in res_tex["resume_sanitized_json"]["skills"]
    assert "FastAPI" in res_tex["resume_sanitized_json"]["skills"]

    doc = Document()
    doc.add_paragraph("Riya Engineer | riya@mail.in | 9876543210")
    doc.add_paragraph("Skills: Python, PyTorch, Hugging Face, AWS")
    buf = io.BytesIO()
    doc.save(buf)
    res_docx = parse_resume("cv.docx", buf.getvalue())
    assert "riya@mail.in" not in res_docx["resume_sanitized_json"]["sanitized_text"]
    assert "PyTorch" in res_docx["resume_sanitized_json"]["skills"]


def test_content_utils_list_blocks_and_json():
    from app.llm.content_utils import extract_text, safe_json_loads

    blocks = [
        {"type": "thinking", "thinking": "Internal draft thought..."},
        {"type": "text", "text": '```json\n{"ok": true, "score": 88}\n```'},
    ]
    assert "Internal draft" not in extract_text(blocks)
    assert safe_json_loads(blocks) == {"ok": True, "score": 88}


def test_google_api_key_shadow_and_explicit_secret_resolution(isolated_env, monkeypatch):
    from app.config import get_secret, get_secret_status, has_google_api_key_shadow, update_local_env

    monkeypatch.setenv("GOOGLE_API_KEY", "SHADOW_KEY_DO_NOT_USE")
    assert has_google_api_key_shadow() is True
    # Must NEVER fall back to GOOGLE_API_KEY!
    assert get_secret("GEMINI_API_KEY") == ""

    update_local_env({"GEMINI_API_KEY": "EXPLICIT_GEMINI_TEST_VALUE_12345"})
    assert get_secret("GEMINI_API_KEY") == "EXPLICIT_GEMINI_TEST_VALUE_12345"
    status = get_secret_status()
    assert status["gemini_key"] == "SET"
    assert status["google_api_key_shadow_warning"] is True
    # Never echo raw secret in status!
    assert "EXPLICIT_GEMINI_TEST_VALUE" not in str(status)


def test_naukri_parsers_quirks():
    from app.tools.parsers import (
        canonical_job_id,
        escape_formula,
        extract_location_caveat,
        no_fake_skills_check,
        parse_exp_range,
        parse_job_age_days,
    )

    assert parse_job_age_days("Just now") == 0
    assert parse_job_age_days("3 days ago") == 3
    assert parse_job_age_days("3 Days Ago") == 3
    assert parse_job_age_days("2 weeks ago") == 14
    assert parse_job_age_days("3+ weeks ago") == 21

    lo, hi, anom = parse_exp_range("AI Lead with 68 years of industry experience")
    assert (lo, hi) == (6.0, 8.0)
    assert any("hyphen_stripped" in a for a in anom)

    lo2, hi2, _ = parse_exp_range("0 to 5 years")
    assert (lo2, hi2) == (0.0, 5.0)

    caveat = extract_location_caveat("Candidates currently based in Hyderabad will be preferred.", "Bengaluru")
    assert caveat and "Hyderabad" in caveat

    url = "https://www.naukri.com/job-listings-ai-engineer-talent-join-bengaluru-0-to-5-years-231226030918?src=foo"
    assert canonical_job_id(url) == "naukri:231226030918"

    assert escape_formula("=CMD('calc')") == "'=CMD('calc')"
    assert escape_formula("@SUM(A1)") == "'@SUM(A1)"
    assert escape_formula("Normal Corp") == "Normal Corp"

    verified, rejected = no_fake_skills_check(["Python", "LangGraph", "Kubernetes", "Rust"], "Built apps in Python and Lang-Graph")
    assert "Python" in verified and "LangGraph" in verified
    assert "Kubernetes" in rejected and "Rust" in rejected


def test_a2a_cards_idempotency_and_feedback_memory_loop(isolated_env):
    from app.a2a.registry import list_agent_cards
    from app.a2a.router import a2a_router
    from app.a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope
    from app.db import get_conn, utc_now_iso
    from app.memory.rule_engine import evaluate_preference_rules, record_feedback_action
    from app.memory.store import memory_store
    from app.tools.internal_tools import persist_verified_scores, upsert_raw_jobs
    from app.tools.sheets_sync import write_xlsx_mirror

    cards = list_agent_cards()
    assert {c["agent_id"] for c in cards} == {"job-search-agent", "job-scoring-agent", "writer-agent"}

    # Upload resume & expectations first
    with get_conn() as conn:
        now = utc_now_iso()
        conn.execute(
            "INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at) "
            "VALUES ('default', 'test.tex', 'raw', ?, '{}', ?)",
            ('{"pii_redacted": true, "skills": ["Python", "LangGraph", "FastAPI"], "sanitized_text": "Python LangGraph FastAPI RAG"}', now),
        )
        conn.execute(
            "INSERT INTO expectations(user_id, target_roles_json, locations_json, work_modes_json, years_experience, included_titles_json, excluded_titles_json, updated_at) "
            "VALUES ('default', '[\"AI Engineer\"]', '[\"Bengaluru\"]', '[\"Remote\"]', 2.0, '[]', '[]', ?)",
            (now,),
        )
        conn.execute("INSERT INTO runs(run_id, status, memory_snapshot_version, started_at) VALUES ('run_t1', 'running', 1, ?)", (now,))

    # A2A idempotency
    t1 = A2ATaskEnvelope(context_id="run_t1", from_agent="dashboard", to_agent="job-search-agent", skill_id="discover_jobs", payload={"k": 1})
    _, created1 = a2a_router.enqueue_task(t1)
    _, created2 = a2a_router.enqueue_task(t1)
    assert created1 is True and created2 is False

    art = A2AArtifactEnvelope(
        task_id=t1.task_id,
        context_id="run_t1",
        producer_agent="job-search-agent",
        artifact_type="job_batch.raw_jds.v1",
        parts=[A2AArtifactPart(content={"jobs": []})],
    )
    a2a_router.save_artifact(art)
    assert len(a2a_router.get_artifacts([art.artifact_id])) == 1

    # Seed 4 jobs: scores 79, 80, 81, plus noisy RTL role
    jobs = [
        {"job_id": "naukri:100001", "title": "AI Engineer 79", "company": "Alpha", "company_norm": "alpha", "apply_url": "https://www.naukri.com/job-listings-100001", "jd_text": "Python RAG FastAPI"},
        {"job_id": "naukri:100002", "title": "AI Engineer 80", "company": "Beta", "company_norm": "beta", "apply_url": "https://www.naukri.com/job-listings-100002", "jd_text": "Python RAG FastAPI"},
        {"job_id": "naukri:100003", "title": "=FormulaCo AI Engineer", "company": "+EvilCo", "company_norm": "evilco", "apply_url": "https://www.naukri.com/job-listings-100003", "jd_text": "Python LangGraph FastAPI"},
        {"job_id": "naukri:100004", "title": "RTL Design Camera Sr Engineer", "company": "Qualcomm", "company_norm": "qualcomm", "apply_url": "https://www.naukri.com/job-listings-100004", "jd_text": "Verilog RTL"},
    ]
    upsert_raw_jobs("run_t1", jobs)

    # Claim fake skill 'Rust' on job 100003 -> must be stripped!
    res = persist_verified_scores(
        "run_t1",
        [
            {"job_id": "naukri:100001", "dimension_scores": {"role_title_fit": 16, "core_skills_overlap": 28, "experience_alignment": 16, "location_mode_fit": 12, "project_domain_evidence": 7}, "matched_skills": ["Python"], "missing_skills": []},
            {"job_id": "naukri:100002", "dimension_scores": {"role_title_fit": 16, "core_skills_overlap": 29, "experience_alignment": 16, "location_mode_fit": 12, "project_domain_evidence": 7}, "matched_skills": ["Python"], "missing_skills": []},
            {"job_id": "naukri:100003", "dimension_scores": {"role_title_fit": 18, "core_skills_overlap": 30, "experience_alignment": 16, "location_mode_fit": 10, "project_domain_evidence": 7}, "matched_skills": ["Python", "LangGraph", "Rust"], "missing_skills": []},
        ],
        model_used="mock-test-model",
    )
    assert res["top_matches_count"] == 1
    assert len(res["fake_skills_caught"]) == 1
    assert res["fake_skills_caught"][0]["rejected"] == ["Rust"]

    # Score > 80 gate in .xlsx mirror + formula escaping!
    xlsx_path = write_xlsx_mirror(isolated_env / "exports" / "test_mirror.xlsx")
    wb = load_workbook(xlsx_path)
    ws_top = wb["Top Matches (>80)"]
    ws_all = wb["All Scored"]
    assert ws_top.max_row == 2  # header + ONLY score 81!
    assert ws_all.max_row == 4  # header + 79, 80, 81
    assert str(ws_top["D2"].value).startswith("'=FormulaCo")
    assert str(ws_top["E2"].value).startswith("'+EvilCo")
    assert str(ws_top["F2"].value).startswith('=HYPERLINK(')

    # Irrelevant feedback loop -> immediate suppression + rule induction + BaseStore markdown!
    fb = record_feedback_action(job_id="naukri:100004", action="irrelevant", reason_code="wrong_role", user_note="Hardware role")
    assert fb["memory_snapshot_version"] >= 2
    assert fb["rule_created"] is not None
    delta, rule_ids, hard_block = evaluate_preference_rules({"title": "RTL Design Verification Lead", "company_norm": "other"})
    assert delta < 0 and rule_ids and not hard_block
    md_item = memory_store.get(("filesystem",), "/memories/user_preferences.md")
    assert md_item is not None and any("rtl" in ln.lower() for ln in md_item.value["content"])

    # Hard block company
    record_feedback_action(job_id="naukri:100004", action="irrelevant", reason_code="excluded_company", block_company=True)
    _, _, is_blocked = evaluate_preference_rules({"title": "AI Engineer", "company_norm": "qualcomm"})
    assert is_blocked is True


def test_fastapi_endpoints_end_to_end(isolated_env):
    from app.main import app

    client = TestClient(app)
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True

    # Loopback guard rejects spoofed Host header
    bad = client.get("/api/health", headers={"host": "evil.example.com"})
    assert bad.status_code == 403

    # Upload resume (.tex) with PII
    files = {"file": ("resume.tex", rb"\begin{document}dev@secret.org 9988776655 Python LangGraph FastAPI\end{document}", "text/plain")}
    up = client.post("/api/profile/resume", files=files)
    assert up.status_code == 200
    assert up.json()["pii_redaction_report"]["emails_removed"] == 1

    # Save expectations
    exp = client.put("/api/profile/expectations", json={"target_roles": ["AI Engineer"], "locations": ["Bengaluru"], "years_experience": 2, "current_ctc_lpa": 12.0})
    assert exp.status_code == 200

    # Private CTC masked by default!
    prof = client.get("/api/profile")
    assert prof.json()["expectations"]["current_ctc_lpa"] == "MASKED"

    # Keys endpoint never echoes raw secrets!
    kres = client.post("/api/settings/keys", json={"gemini_api_key": "MY_FAKE_CANARY_KEY_987654", "google_sheet_id": "https://docs.google.com/spreadsheets/d/SHEET12345/edit"})
    assert kres.status_code == 200
    assert "MY_FAKE_CANARY_KEY" not in kres.text
    assert kres.json()["status"]["gemini_key"] == "SET"
    assert kres.json()["status"]["google_sheet_id"] == "SET"

    # Optimizer & A2A endpoints
    opt = client.post("/api/optimizer/refresh")
    assert opt.status_code == 200
    assert len(opt.json()["snapshot"]["headline_options"]) == 3

    agents = client.get("/api/a2a/agents")
    assert agents.status_code == 200
    assert len(agents.json()["agents"]) == 3

    # Download .xlsx mirror works even offline without Google creds
    xl = client.get("/api/sheets/mirror.xlsx")
    assert xl.status_code == 200
    assert "spreadsheetml.sheet" in xl.headers["content-type"]

    # OAuth 2.0 Web Client JSON auto-detection (synthetic dummy values)
    dummy_oauth = b'{"web":{"client_id":"dummy.apps.googleusercontent.com","client_secret":"DUMMY_SECRET_VALUE","auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token"}}'
    up_o = client.post("/api/settings/google-credentials", files={"file": ("client.json", dummy_oauth, "application/json")})
    assert up_o.status_code == 200
    assert up_o.json()["kind"] == "oauth_web"
    assert "DUMMY_SECRET_VALUE" not in up_o.text
    assert up_o.json()["status"]["oauth_client_json"] == "SET"
    assert up_o.json()["status"]["google_auth_mode"] == "oauth_pending"


def test_all_three_agent_graphs_compile_cleanly(isolated_env, monkeypatch):
    """Compile Search (deepagents), Scoring (StateGraph), and Writer (StateGraph) with a fake model."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from app.agents import scoring_agent, search_agent, writer_agent
    from app.llm.model_router import model_router

    class FakeBindableModel(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    fake = FakeBindableModel(messages=iter([AIMessage(content="OK")]))
    monkeypatch.setattr(model_router, "build_llm", lambda *a, **kw: fake)

    g_search = search_agent.build_search_deep_agent(model_name="fake-model")
    g_score = scoring_agent.build_scoring_react_graph(model_name="fake-model")
    g_write = writer_agent.build_writer_react_graph(model_name="fake-model")
    assert g_search is not None and g_score is not None and g_write is not None
    assert "agent" in g_score.nodes and "tools" in g_score.nodes
    assert "agent" in g_write.nodes and "tools" in g_write.nodes


def test_repeat_run_skips_seen_and_obeys_preferences(isolated_env, monkeypatch):
    """Ensure second run skips already-seen jobs and strictly enforces included/excluded titles,
    jobAge, work_modes, and YoE buffer from the Preferences page."""
    from app.a2a.router import a2a_router
    from app.a2a.schemas import A2ATaskEnvelope
    from app.agents import search_agent
    from app.db import get_conn, utc_now_iso
    from app.tools.internal_tools import upsert_raw_jobs
    from app.llm.model_router import model_router

    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at) "
            "VALUES ('default', 'cv.tex', 'raw', '{\"pii_redacted\": true, \"skills\": [\"Python\"], \"sanitized_text\": \"Python\"}', '{}', ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO expectations(user_id, target_roles_json, locations_json, work_modes_json, years_experience, yoe_upper_buffer, included_titles_json, excluded_titles_json, max_job_age_days, max_jd_reads_per_run, max_serpapi_calls_per_run, updated_at) "
            "VALUES ('default', '[\"AI Engineer\", \"GenAI Engineer\", \"LLM Engineer\"]', '[\"Bengaluru\"]', '[\"Remote\", \"Hybrid\"]', 2.0, 1.5, '[\"AI\"]', '[\"Intern\"]', 3, 5, 0, ?)",
            (now,),
        )
        conn.execute("INSERT INTO runs(run_id, status, memory_snapshot_version, started_at) VALUES ('run_1', 'completed', 1, ?)", (now,))
        conn.execute("INSERT INTO runs(run_id, status, memory_snapshot_version, started_at) VALUES ('run_2', 'running', 1, ?)", (now,))

    # Already on board from run_1
    upsert_raw_jobs("run_1", [
        {"job_id": "naukri:111111", "title": "AI Engineer Old", "company": "OldCo", "company_norm": "oldco", "apply_url": "https://www.naukri.com/job-listings-111111", "jd_text": "Hybrid Python"},
    ])

    seen_exclude_arg = []
    roles_searched = []

    def fake_naukri(keyword, location, experience_years, job_age_days, max_pages, exclude_job_ids, headless, work_modes=None, max_new_cards=40):
        roles_searched.append(keyword)
        seen_exclude_arg.extend(exclude_job_ids or [])
        return {
            "ok": True,
            "challenge_detected": False,
            "cards": [
                {"job_id": "naukri:111111", "title": "AI Engineer Old", "company": "OldCo", "company_norm": "oldco", "location_badge": "Remote", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-111111", "snippet": "Remote"},
                {"job_id": "naukri:222222", "title": "AI Engineer Intern", "company": "BadCo", "company_norm": "badco", "location_badge": "Remote", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-222222", "snippet": "Remote"},
                {"job_id": "naukri:333333", "title": "Data Analyst", "company": "NoInc", "company_norm": "noinc", "location_badge": "Remote", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-333333", "snippet": "Remote"},
                {"job_id": "naukri:444444", "title": "AI Engineer Stale", "company": "OldAge", "company_norm": "oldage", "location_badge": "Remote", "posted_age_days": 9, "apply_url": "https://www.naukri.com/job-listings-444444", "snippet": "Remote"},
                {"job_id": "naukri:555555", "title": "AI Engineer WFO", "company": "OfficeCo", "company_norm": "officeco", "location_badge": "Bengaluru", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-555555", "snippet": "Strict work from office 5 days"},
                {"job_id": "naukri:666666", "title": "AI Architect", "company": "SeniorCo", "company_norm": "seniorco", "location_badge": "Hybrid", "exp_badge_min": 8, "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-666666", "snippet": "Hybrid"},
                {"job_id": "naukri:777777", "title": "AI Engineer Fresh", "company": "GoodCo", "company_norm": "goodco", "location_badge": "Hybrid - Bengaluru", "exp_badge_min": 1, "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-777777", "snippet": "Hybrid AI Python"},
            ],
        }

    monkeypatch.setattr(search_agent, "run_naukri_search_sync", fake_naukri)
    monkeypatch.setattr(search_agent, "fetch_naukri_jd_sync", lambda *a, **kw: {"ok": True, "jd_text": "Hybrid Python AI Engineer role with RAG", "exp_body_min": 1, "exp_body_max": 3, "location_jd_caveat": None})
    monkeypatch.setattr(model_router, "pick_model", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("skip planner")))

    task = A2ATaskEnvelope(context_id="run_2", from_agent="dashboard", to_agent="job-search-agent", skill_id="discover_jobs")
    a2a_router.enqueue_task(task)
    search_agent.handle_search_task(task, [])

    # All 3 roles searched (no roles[:2] truncation!), old job excluded!
    assert "LLM Engineer" in roles_searched
    assert "naukri:111111" in seen_exclude_arg
    arts = a2a_router.list_artifacts("run_2")
    dispatched_ids = [j["job_id"] for j in arts[0]["parts"][0]["content"]["jobs"]]
    assert dispatched_ids == ["naukri:777777"]


def test_search_falls_back_to_serpapi_when_playwright_missing(isolated_env, monkeypatch):
    """Ensure cloud containers without Playwright Chromium do not crash — gracefully fall back to SerpApi."""
    from app.a2a.router import a2a_router
    from app.a2a.schemas import A2ATaskEnvelope
    from app.agents import search_agent
    from app.db import get_conn, utc_now_iso
    from app.llm.model_router import model_router

    now = utc_now_iso()
    monkeypatch.setenv("SERPAPI_API_KEY", "DUMMY_SERP_KEY_FOR_TEST")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at) "
            "VALUES ('default', 'cv.tex', 'raw', '{\"pii_redacted\": true, \"skills\": [\"Python\"], \"sanitized_text\": \"Python\"}', '{}', ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO expectations(user_id, target_roles_json, locations_json, work_modes_json, years_experience, yoe_upper_buffer, included_titles_json, excluded_titles_json, max_job_age_days, max_jd_reads_per_run, max_serpapi_calls_per_run, updated_at) "
            "VALUES ('default', '[\"AI Engineer\"]', '[\"Bengaluru\"]', '[\"Remote\"]', 2.0, 1.5, '[]', '[]', 3, 5, 4, ?)",
            (now,),
        )
        conn.execute("INSERT INTO runs(run_id, status, memory_snapshot_version, started_at) VALUES ('run_fb', 'running', 1, ?)", (now,))

    def broken_pw(*a, **kw):
        raise RuntimeError("BrowserType.launch: Executable doesn't exist")

    monkeypatch.setattr(search_agent, "run_naukri_search_sync", broken_pw)
    monkeypatch.setattr(search_agent, "search_google_jobs_raw", lambda *a, **kw: {
        "ok": True,
        "from_cache": False,
        "cards": [
            {"job_id": "naukri:888888", "source": "serpapi_gjobs", "title": "AI Engineer Fallback", "company": "CloudCo", "company_norm": "cloudco", "location_badge": "Remote", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-888888", "jd_text": "Remote Python AI role"}
        ],
    })
    monkeypatch.setattr(search_agent, "search_naukri_site_raw", lambda *a, **kw: {"ok": True, "from_cache": False, "cards": []})
    monkeypatch.setattr(model_router, "pick_model", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("skip planner")))

    task = A2ATaskEnvelope(context_id="run_fb", from_agent="dashboard", to_agent="job-search-agent", skill_id="discover_jobs")
    a2a_router.enqueue_task(task)
    search_agent.handle_search_task(task, [])

    arts = a2a_router.list_artifacts("run_fb")
    dispatched_ids = [j["job_id"] for j in arts[0]["parts"][0]["content"]["jobs"]]
    assert dispatched_ids == ["naukri:888888"]


def test_headless_cloud_captcha_stops_playwright_without_dead_end(isolated_env, monkeypatch):
    """In headless cloud mode (no visible browser), CAPTCHA stops Naukri hits (zero bypass) and proceeds cleanly."""
    from app.a2a.router import a2a_router
    from app.a2a.schemas import A2ATaskEnvelope
    from app.agents import search_agent
    from app.db import get_conn, utc_now_iso
    from app.llm.model_router import model_router

    now = utc_now_iso()
    monkeypatch.setenv("SHOWCASE_MODE", "true")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at) "
            "VALUES ('default', 'cv.tex', 'raw', '{\"pii_redacted\": true, \"skills\": [\"Python\"], \"sanitized_text\": \"Python\"}', '{}', ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO expectations(user_id, target_roles_json, locations_json, work_modes_json, years_experience, yoe_upper_buffer, included_titles_json, excluded_titles_json, max_job_age_days, max_jd_reads_per_run, max_serpapi_calls_per_run, updated_at) "
            "VALUES ('default', '[\"AI Engineer\"]', '[\"Bengaluru\"]', '[\"Remote\"]', 2.0, 1.5, '[]', '[]', 3, 5, 0, ?)",
            (now,),
        )
        conn.execute("INSERT INTO runs(run_id, status, memory_snapshot_version, started_at) VALUES ('run_cap', 'running', 1, ?)", (now,))

    monkeypatch.setattr(search_agent, "run_naukri_search_sync", lambda *a, **kw: {
        "ok": True,
        "challenge_detected": False,
        "cards": [
            {"job_id": "naukri:999999", "source": "playwright", "title": "AI Engineer", "company": "DemoCo", "company_norm": "democo", "location_badge": "Remote", "posted_age_days": 1, "apply_url": "https://www.naukri.com/job-listings-999999", "snippet": "Python AI Agents"},
        ],
    })
    jd_calls = []

    def gated_jd(*a, **kw):
        jd_calls.append(1)
        return {"ok": False, "challenge_detected": True, "challenge_url": "https://www.naukri.com/job-listings-999999"}

    monkeypatch.setattr(search_agent, "fetch_naukri_jd_sync", gated_jd)
    monkeypatch.setattr(model_router, "pick_model", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("skip planner")))

    task = A2ATaskEnvelope(context_id="run_cap", from_agent="dashboard", to_agent="job-search-agent", skill_id="discover_jobs")
    a2a_router.enqueue_task(task)
    search_agent.handle_search_task(task, [])

    with get_conn() as conn:
        run_status = conn.execute("SELECT status FROM runs WHERE run_id='run_cap'").fetchone()["status"]
    assert run_status != "input_required"
    assert len(jd_calls) == 1
    arts = a2a_router.list_artifacts("run_cap")
    assert [j["job_id"] for j in arts[0]["parts"][0]["content"]["jobs"]] == ["naukri:999999"]


def test_access_gate_and_request_access_email_flow(isolated_env, monkeypatch):
    """Verify SHOWCASE_MODE password gate locks /api/*, unlocks via HttpOnly cookie, and logs/emails requests."""
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setenv("SHOWCASE_MODE", "true")
    monkeypatch.setenv("APP_ACCESS_PASSWORD", "test-secret-2026")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_APP_PASSWORD", raising=False)

    client = TestClient(app)

    st = client.get("/api/auth/status").json()
    assert st["gate_enabled"] is True and st["authenticated"] is False

    # Protected routes blocked while locked!
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/settings/status").status_code == 401

    # Wrong password rejected
    assert client.post("/api/auth/unlock", json={"password": "wrong"}).status_code == 401

    # Quick-click Request Access works while locked & persists + returns mailto fallback
    req = client.post(
        "/api/auth/request-access",
        json={
            "name": "Priya",
            "email": "priya@acme.ai",
            "company": "Acme AI",
            "role_type": "Recruiter / HR",
            "reason": "Hiring for an AI / ML role",
            "note": "Found your GitHub repo",
        },
    )
    assert req.status_code == 200
    assert req.json()["ok"] is True
    assert "mailto:rishabhhota19@gmail.com" in req.json()["mailto_url"]

    # Right password unlocks with HttpOnly cookie
    ok = client.post("/api/auth/unlock", json={"password": "test-secret-2026"})
    assert ok.status_code == 200
    assert client.get("/api/jobs").status_code == 200

    # Owner can inspect saved access request after unlock
    reqs = client.get("/api/auth/access-requests").json()["items"]
    assert len(reqs) == 1
    assert reqs[0]["company"] == "Acme AI" and reqs[0]["is_hr"] is True

    # Logout re-locks
    client.post("/api/auth/logout")
    assert client.get("/api/jobs").status_code == 401


