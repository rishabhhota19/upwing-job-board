"""Pydantic v2 A2A Task/Artifact Envelopes and Scoring batch schemas."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

TaskStatus = Literal[
    "submitted",
    "working",
    "input_required",
    "completed",
    "failed",
    "canceled",
]

ArtifactType = Literal[
    "job_batch.raw_jds.v1",
    "job_batch.scored.v1",
    "feedback.irrelevant.v1",
    "run.summary_and_optimizer.v1",
]


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:20]
    return f"{prefix}{raw}" if prefix else raw


def compute_checksum(data: Any) -> str:
    payload = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_idempotency_key(context_id: str, to_agent: str, skill_id: str, payload: Any) -> str:
    raw = f"{context_id}|{to_agent}|{skill_id}|{compute_checksum(payload)}"
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class A2AArtifactPart(BaseModel):
    kind: Literal["data", "text", "file_ref"] = "data"
    mime_type: str = "application/json"
    content: Dict[str, Any] | str


class A2AArtifactEnvelope(BaseModel):
    protocol: Literal["a2a-local-v1"] = "a2a-local-v1"
    artifact_id: str = Field(default_factory=lambda: new_id("art_"))
    task_id: str
    context_id: str
    producer_agent: str
    artifact_type: ArtifactType
    schema_version: str = "1.0.0"
    pii_redacted: Literal[True] = True
    parts: List[A2AArtifactPart]
    checksum_sha256: str = ""
    provenance: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=now_utc)

    def model_post_init(self, __context: Any) -> None:
        if not self.checksum_sha256:
            self.checksum_sha256 = compute_checksum([p.model_dump() for p in self.parts])


class A2ATaskEnvelope(BaseModel):
    protocol: Literal["a2a-local-v1"] = "a2a-local-v1"
    task_id: str = Field(default_factory=lambda: new_id("tsk_"))
    context_id: str
    trace_id: str = Field(default_factory=lambda: new_id("tr_"))
    parent_task_id: Optional[str] = None
    from_agent: str
    to_agent: str
    skill_id: str
    status: TaskStatus = "submitted"
    priority: Literal["low", "normal", "high"] = "normal"
    idempotency_key: str = ""
    memory_snapshot_version: int = 1
    input_artifact_ids: List[str] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[Dict[str, Any]] = None
    retry_count: int = 0
    created_at: datetime = Field(default_factory=now_utc)
    updated_at: datetime = Field(default_factory=now_utc)

    def model_post_init(self, __context: Any) -> None:
        if not self.idempotency_key:
            self.idempotency_key = compute_idempotency_key(
                self.context_id,
                self.to_agent,
                self.skill_id,
                {"artifacts": self.input_artifact_ids, "payload": self.payload},
            )


class DimensionScores(BaseModel):
    role_title_fit: int = Field(..., ge=0, le=20)
    core_skills_overlap: int = Field(..., ge=0, le=35)
    experience_alignment: int = Field(..., ge=0, le=20)
    location_mode_fit: int = Field(..., ge=0, le=15)
    project_domain_evidence: int = Field(..., ge=0, le=10)


class JobScoreItem(BaseModel):
    job_id: str
    dimension_scores: DimensionScores
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    resume_evidence_quotes: List[str] = Field(default_factory=list)
    jd_risk_flags: List[str] = Field(default_factory=list)
    concise_summary: str = ""


class BatchScoreResult(BaseModel):
    scores: List[JobScoreItem]
