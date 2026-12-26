"""Synthetic Showcase / Demo Mode seeder (ZERO real user PII, ZERO secrets).

Allows anyone opening a live hosted demo or fresh clone to explore every feature:
score rings, JD mismatch flags, Naukri Optimizer, Memory & A2A cards, .xlsx export,
and interactive Apply / Irrelevant feedback loop.
"""

from __future__ import annotations

from .a2a.router import a2a_router
from .a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope
from .db import bump_memory_version, get_conn, json_dumps, utc_now_iso
from .memory.store import memory_store, sync_preferences_markdown
from .tools.internal_tools import generate_naukri_optimizer_snapshot, persist_verified_scores, upsert_raw_jobs


def seed_demo_data() -> dict:
    """Populate realistic synthetic AI/ML jobs & grounded resume into local SQLite."""
    now = utc_now_iso()
    run_id = "run_demo_showcase"

    demo_resume = {
        "pii_redacted": True,
        "source_filename": "demo_ai_engineer_resume.tex",
        "skills": [
            "Python", "FastAPI", "LangChain", "LangGraph", "RAG", "AI Agents",
            "LLM", "Generative AI", "PyTorch", "Hugging Face", "Transformers",
            "Docker", "PostgreSQL", "FAISS", "AWS", "OpenAI", "Gemini", "Evaluation",
        ],
        "years_experience_estimate": 2.0,
        "summary": "Applied AI Engineer specializing in multi-agent LangGraph systems, grounded RAG pipelines, and FastAPI microservices.",
        "experience_bullets": [
            "Built a production multi-agent RAG assistant using LangGraph, FastAPI, and FAISS serving 4k+ internal queries/day.",
            "Designed automated evaluation harnesses measuring citation grounding, tool-call accuracy, and latency.",
            "Containerized PyTorch & Hugging Face Transformer inference workers on AWS with Docker.",
        ],
        "project_bullets": [
            "Open-source autonomous job triage OS combining Playwright, SerpApi, LangGraph StateGraph, and DeepAgents.",
            "Real-time prompt-guard & PII redaction middleware blocking sensitive tokens prior to LLM inference.",
        ],
        "education": ["B.Tech in Computer Science (Synthetic Demo Profile)"],
        "sanitized_text": (
            "Applied AI Engineer Python FastAPI LangChain LangGraph RAG AI Agents LLM Generative AI "
            "PyTorch Hugging Face Transformers Docker PostgreSQL FAISS AWS OpenAI Gemini Evaluation "
            "Built multi-agent RAG assistant using LangGraph FastAPI FAISS evaluation latency Docker AWS."
        ),
    }

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at)
            VALUES ('default', 'demo_ai_engineer_resume.tex', ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                resume_filename=excluded.resume_filename,
                resume_sanitized_json=excluded.resume_sanitized_json,
                pii_redaction_report_json=excluded.pii_redaction_report_json,
                updated_at=excluded.updated_at
            """,
            (
                demo_resume["sanitized_text"],
                json_dumps(demo_resume),
                json_dumps({"emails_removed": 1, "phones_removed": 1, "addresses_removed": 1, "ctc_mentions_removed": 1, "secrets_removed": 0}),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO expectations(
                user_id, target_roles_json, locations_json, work_modes_json,
                years_experience, yoe_upper_buffer, current_ctc_lpa, expected_ctc_lpa,
                notice_period_days, included_titles_json, excluded_titles_json,
                max_job_age_days, max_jd_reads_per_run, max_serpapi_calls_per_run, updated_at
            ) VALUES ('default', ?, ?, ?, 2.0, 1.5, NULL, NULL, 30, '[]', ?, 3, 20, 6, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                target_roles_json=excluded.target_roles_json,
                locations_json=excluded.locations_json,
                work_modes_json=excluded.work_modes_json,
                updated_at=excluded.updated_at
            """,
            (
                json_dumps(["AI Engineer", "GenAI Engineer", "LLM Engineer"]),
                json_dumps(["Bengaluru", "Remote"]),
                json_dumps(["Remote", "Hybrid"]),
                json_dumps(["RTL Design", "Hardware", "Sales", "BPO"]),
                now,
            ),
        )
        conn.execute(
            "INSERT OR REPLACE INTO runs(run_id, status, memory_snapshot_version, primary_model, serpapi_calls_used, started_at, finished_at) "
            "VALUES (?, 'completed', 2, 'gemini-3.5-flash-lite', 2, ?, ?)",
            (run_id, now, now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO learned_rules(rule_id, rule_type, pattern, delta, confidence, enabled, source_job_ids_json, triggered_count, user_edited, created_at, updated_at) "
            "VALUES ('pos_demo_langgraph', 'positive_boost', 'agentic', 3, 0.80, 1, '[]', 2, 0, ?, ?)",
            (now, now),
        )
        mem_ver = bump_memory_version(conn)

    sample_jobs = [
        {
            "job_id": "naukri:900100200301",
            "source": "playwright+serpapi",
            "title": "AI Engineer — Agentic Systems & RAG",
            "company": "Helix Labs (Demo)",
            "company_norm": "helix labs",
            "location_badge": "Hybrid · Bengaluru",
            "location_jd_caveat": None,
            "exp_badge": "1-4 Yrs",
            "exp_body_min": 1.0,
            "exp_body_max": 3.0,
            "salary_text": "16-24 Lacs PA",
            "posted_age_raw": "1 day ago",
            "posted_age_days": 1,
            "is_promoted": False,
            "apply_url": "https://www.naukri.com/ai-engineer-jobs-in-bengaluru",
            "jd_text": "Build production multi-agent workflows with LangGraph, LangChain, FastAPI, FAISS, RAG evaluation harnesses, and Docker on AWS. Python mastery required.",
        },
        {
            "job_id": "naukri:900100200302",
            "source": "playwright",
            "title": "GenAI / LLM Engineer",
            "company": "VectorStack AI (Demo)",
            "company_norm": "vectorstack ai",
            "location_badge": "Remote",
            "location_jd_caveat": None,
            "exp_badge": "1-3 Yrs",
            "exp_body_min": 1.0,
            "exp_body_max": 3.0,
            "salary_text": "14-20 Lacs PA",
            "posted_age_raw": "Today",
            "posted_age_days": 0,
            "is_promoted": False,
            "apply_url": "https://www.naukri.com/genai-engineer-jobs",
            "jd_text": "Design grounded LLM assistants using OpenAI, Gemini, Hugging Face Transformers, PostgreSQL, and automated eval pipelines. Remote-first team.",
        },
        {
            "job_id": "naukri:900100200303",
            "source": "playwright",
            "title": "Applied AI Engineer (Voice & Agents)",
            "company": "PulseVoice Tech (Demo)",
            "company_norm": "pulsevoice tech",
            "location_badge": "Remote (Hiring office: Bengaluru)",
            "location_jd_caveat": "Candidates currently based in Hyderabad will be preferred",
            "exp_badge": "0-5 Yrs",
            "exp_body_min": 2.0,
            "exp_body_max": 4.0,
            "salary_text": "12-18 Lacs PA",
            "posted_age_raw": "2 days ago",
            "posted_age_days": 2,
            "is_promoted": False,
            "apply_url": "https://www.naukri.com/llm-engineer-jobs",
            "jd_text": "Develop Python AI Agents, FastAPI WebSockets, PyTorch, RAG, and LangGraph orchestration. Exposure to Deepgram/Whisper is a plus. Candidates currently based in Hyderabad will be preferred.",
        },
        {
            "job_id": "naukri:900100200304",
            "source": "serpapi_gjobs",
            "title": "ML Engineer — Document Intelligence",
            "company": "FinSight Analytics (Demo)",
            "company_norm": "finsight analytics",
            "location_badge": "Hybrid · Bengaluru",
            "location_jd_caveat": None,
            "exp_badge": "2-4 Yrs",
            "exp_body_min": 2.0,
            "exp_body_max": 4.0,
            "salary_text": "15-22 Lacs PA",
            "posted_age_raw": "2 days ago",
            "posted_age_days": 2,
            "is_promoted": False,
            "apply_url": "https://www.naukri.com/machine-learning-engineer-jobs",
            "jd_text": "Fine-tune Hugging Face Transformers, build RAG extraction pipelines with Python, Docker, and AWS. Experience with LayoutLM / Tesseract OCR helpful.",
        },
        {
            "job_id": "naukri:900100200305",
            "source": "playwright",
            "title": "AI Platform Engineer",
            "company": "CloudGrid Systems (Demo)",
            "company_norm": "cloudgrid systems",
            "location_badge": "Hybrid · Bengaluru",
            "location_jd_caveat": "In-office 4 days/week required",
            "exp_badge": "2-5 Yrs",
            "exp_body_min": 3.0,
            "exp_body_max": 5.0,
            "salary_text": "Not Disclosed",
            "posted_age_raw": "3 days ago",
            "posted_age_days": 3,
            "is_promoted": True,
            "apply_url": "https://www.naukri.com/ai-engineer-jobs-in-bengaluru",
            "jd_text": "Scale Kubernetes, Terraform, vLLM GPU clusters, and FastAPI inference services. 3+ years Kubernetes production experience required.",
        },
        {
            "job_id": "naukri:900100200306",
            "source": "playwright",
            "title": "Camera ISP & Systems Engineer",
            "company": "SiliconCore Corp (Demo)",
            "company_norm": "siliconcore corp",
            "location_badge": "Bengaluru",
            "location_jd_caveat": None,
            "exp_badge": "2-6 Yrs",
            "exp_body_min": 2.0,
            "exp_body_max": 6.0,
            "salary_text": "Not Disclosed",
            "posted_age_raw": "3 days ago",
            "posted_age_days": 3,
            "is_promoted": True,
            "apply_url": "https://www.naukri.com/ai-engineer-jobs-in-bengaluru",
            "jd_text": "Embedded C, SystemVerilog, camera tuning pipeline, silicon bring-up. Click Irrelevant on this card to test the live memory learning loop!",
        },
    ]

    upsert_raw_jobs(run_id, sample_jobs)

    raw_scores = [
        {
            "job_id": "naukri:900100200301",
            "dimension_scores": {"role_title_fit": 20, "core_skills_overlap": 33, "experience_alignment": 18, "location_mode_fit": 14, "project_domain_evidence": 9},
            "matched_skills": ["Python", "LangGraph", "LangChain", "FastAPI", "FAISS", "RAG", "Docker", "AWS", "Evaluation"],
            "missing_skills": [],
            "resume_evidence_quotes": ["Built a production multi-agent RAG assistant using LangGraph, FastAPI, and FAISS"],
            "jd_risk_flags": [],
        },
        {
            "job_id": "naukri:900100200302",
            "dimension_scores": {"role_title_fit": 19, "core_skills_overlap": 31, "experience_alignment": 19, "location_mode_fit": 15, "project_domain_evidence": 8},
            "matched_skills": ["Python", "LLM", "OpenAI", "Gemini", "Hugging Face", "Transformers", "PostgreSQL", "Evaluation"],
            "missing_skills": [],
            "resume_evidence_quotes": ["Designed automated evaluation harnesses measuring citation grounding and latency"],
            "jd_risk_flags": [],
        },
        {
            "job_id": "naukri:900100200303",
            "dimension_scores": {"role_title_fit": 18, "core_skills_overlap": 29, "experience_alignment": 17, "location_mode_fit": 11, "project_domain_evidence": 9},
            "matched_skills": ["Python", "AI Agents", "FastAPI", "PyTorch", "RAG", "LangGraph"],
            "missing_skills": ["Deepgram", "Whisper", "WebSockets"],
            "resume_evidence_quotes": ["Open-source autonomous job triage OS combining Playwright and LangGraph"],
            "jd_risk_flags": ["Card says Remote (Bengaluru) but JD prefers Hyderabad"],
        },
        {
            "job_id": "naukri:900100200304",
            "dimension_scores": {"role_title_fit": 16, "core_skills_overlap": 27, "experience_alignment": 18, "location_mode_fit": 13, "project_domain_evidence": 8},
            "matched_skills": ["Python", "Hugging Face", "Transformers", "RAG", "Docker", "AWS"],
            "missing_skills": ["LayoutLM", "Tesseract OCR"],
            "resume_evidence_quotes": ["Containerized PyTorch & Hugging Face Transformer inference workers on AWS"],
            "jd_risk_flags": [],
        },
        {
            "job_id": "naukri:900100200305",
            "dimension_scores": {"role_title_fit": 14, "core_skills_overlap": 19, "experience_alignment": 14, "location_mode_fit": 9, "project_domain_evidence": 7},
            "matched_skills": ["FastAPI", "Docker"],
            "missing_skills": ["Kubernetes", "Terraform", "vLLM"],
            "resume_evidence_quotes": ["Containerized inference workers with Docker"],
            "jd_risk_flags": ["In-office 4 days/week conflicts with Hybrid preference"],
        },
        {
            "job_id": "naukri:900100200306",
            "dimension_scores": {"role_title_fit": 4, "core_skills_overlap": 3, "experience_alignment": 12, "location_mode_fit": 8, "project_domain_evidence": 2},
            "matched_skills": [],
            "missing_skills": ["Embedded C", "SystemVerilog", "ISP Tuning"],
            "resume_evidence_quotes": [],
            "jd_risk_flags": ["Promoted hardware role mis-indexed under AI Engineer search"],
        },
    ]

    persist_verified_scores(run_id, raw_scores, model_used="gemini-3.5-flash-lite")
    generate_naukri_optimizer_snapshot(run_id)
    sync_preferences_markdown()

    # Record synthetic A2A task trace so Memory & A2A view showcases full envelope lineage
    t1 = A2ATaskEnvelope(context_id=run_id, from_agent="dashboard", to_agent="job-search-agent", skill_id="discover_jobs", status="completed", memory_snapshot_version=mem_ver)
    a2a_router.enqueue_task(t1)
    a1 = A2AArtifactEnvelope(task_id=t1.task_id, context_id=run_id, producer_agent="job-search-agent", artifact_type="job_batch.raw_jds.v1", parts=[A2AArtifactPart(content={"job_count": 6})])
    a2a_router.save_artifact(a1)
    t2 = A2ATaskEnvelope(context_id=run_id, trace_id=t1.trace_id, parent_task_id=t1.task_id, from_agent="job-search-agent", to_agent="job-scoring-agent", skill_id="score_job_batch", status="completed", memory_snapshot_version=mem_ver, input_artifact_ids=[a1.artifact_id])
    a2a_router.enqueue_task(t2)
    a2 = A2AArtifactEnvelope(task_id=t2.task_id, context_id=run_id, producer_agent="job-scoring-agent", artifact_type="job_batch.scored.v1", parts=[A2AArtifactPart(content={"scored_count": 6, "top_matches": 4})])
    a2a_router.save_artifact(a2)
    t3 = A2ATaskEnvelope(context_id=run_id, trace_id=t1.trace_id, parent_task_id=t2.task_id, from_agent="job-scoring-agent", to_agent="writer-agent", skill_id="publish_and_sync", status="completed", memory_snapshot_version=mem_ver, input_artifact_ids=[a2.artifact_id])
    a2a_router.enqueue_task(t3)

    memory_store.put(("state", "default", "demo_seeded"), "active", {"run_id": run_id, "ts": now})
    return {"ok": True, "run_id": run_id, "jobs_seeded": len(sample_jobs), "memory_snapshot_version": mem_ver}
