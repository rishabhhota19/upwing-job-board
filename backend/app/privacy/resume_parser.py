"""Resume parser for .pdf, .docx, and .tex files producing raw + PII-stripped JSON."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Dict, List

from docx import Document
from pypdf import PdfReader

from .pii_redactor import redact_text

# Curated technical skill vocabulary for deterministic extraction (strictly resume-grounded!)
COMMON_SKILLS = [
    "Python", "Java", "C++", "C#", "Go", "Golang", "Rust", "JavaScript", "TypeScript", "SQL",
    "PyTorch", "TensorFlow", "Keras", "JAX", "Scikit-learn", "scikit-learn", "XGBoost", "LightGBM",
    "Hugging Face", "Transformers", "NLP", "Computer Vision", "OpenCV", "OCR", "LLM", "LLMs",
    "Generative AI", "GenAI", "RAG", "LangChain", "LangGraph", "LlamaIndex", "CrewAI", "AutoGen",
    "MCP", "AI Agents", "Multi-Agent", "Prompt Engineering", "Fine-tuning", "LoRA", "QLoRA",
    "PEFT", "RLHF", "DPO", "vLLM", "Ollama", "TensorRT", "ONNX", "OpenAI", "Gemini", "Claude",
    "Bedrock", "Vertex AI", "FastAPI", "Flask", "Django", "Node.js", "React", "Next.js",
    "REST API", "GraphQL", "WebSockets", "gRPC", "Docker", "Kubernetes", "Terraform",
    "AWS", "GCP", "Azure", "MLflow", "Weights & Biases", "W&B", "Airflow", "Kafka", "Spark",
    "PySpark", "Databricks", "Snowflake", "BigQuery", "PostgreSQL", "MySQL", "MongoDB", "Redis",
    "Pinecone", "FAISS", "Chroma", "ChromaDB", "Weaviate", "Qdrant", "Milvus", "Elasticsearch",
    "pgvector", "Git", "GitHub Actions", "CI/CD", "Linux", "Playwright", "Selenium", "Streamlit",
    "Gradio", "Pandas", "NumPy", "Matplotlib", "Power BI", "Tableau", "Deepgram", "Whisper",
    "ElevenLabs", "LiveKit", "ASR", "STT", "TTS", "Voice AI", "Evaluation", "Eval", "Observability",
    "LangSmith", "Langfuse", "OpenTelemetry", "Grafana", "Prometheus", "Ray", "Triton",
    "VLM", "Multimodal", "Diffusion", "YOLO", "CUDA", "Numba", "SciPy", "Optuna",
    "Distributed Systems", "Microservices", "System Design", "Excel", "Google Sheets",
]

SECTION_HEADERS = {
    "summary": re.compile(r"^(?:summary|profile|objective|about(?:\s+me)?)$", re.I),
    "skills": re.compile(r"^(?:skills|technical\s+skills|core\s+competencies|tech\s+stack|technologies|tools)$", re.I),
    "experience": re.compile(r"^(?:experience|work\s+experience|employment|professional\s+experience|internships?)$", re.I),
    "projects": re.compile(r"^(?:projects|key\s+projects|personal\s+projects|selected\s+projects)$", re.I),
    "education": re.compile(r"^(?:education|academics|qualifications)$", re.I),
    "certifications": re.compile(r"^(?:certifications?|licenses?|awards|publications?)$", re.I),
}


def strip_latex(tex: str) -> str:
    """Convert .tex resume source into clean readable text without losing content."""
    # Remove comments (unescaped %)
    lines = [re.sub(r"(?<!\\)%.*$", "", ln) for ln in tex.splitlines()]
    text = "\n".join(lines)
    # Remove preamble before \begin{document}
    if r"\begin{document}" in text:
        text = text.split(r"\begin{document}", 1)[1]
    text = text.replace(r"\end{document}", "")
    # Common resume macros
    text = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:section|subsection)\*?\{([^}]*)\}", r"\n\n\1\n", text)
    text = re.sub(r"\\resumeItem\{([^}]*)\}", r"\n- \1", text)
    text = re.sub(r"\\item\b", r"\n- ", text)
    text = re.sub(r"\\(?:textbf|textit|emph|underline|small|large|Large|LARGE|scshape)\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\begin\{[^}]*\}(?:\[[^\]]*\])?", "\n", text)
    text = re.sub(r"\\end\{[^}]*\}", "\n", text)
    text = re.sub(r"\\\\(?:\[[^\]]*\])?", "\n", text)
    # Remaining commands
    text = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", text)
    text = text.replace("{", " ").replace("}", " ").replace("\\&", "&").replace("\\%", "%").replace("\\_", "_")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_raw_text(filename: str, content_bytes: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(content_bytes))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return "\n".join(pages).strip()
    if ext == ".docx":
        doc = Document(io.BytesIO(content_bytes))
        parts: List[str] = [p.text for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_txt:
                    parts.append(row_txt)
        return "\n".join(parts).strip()
    if ext == ".tex":
        return strip_latex(content_bytes.decode("utf-8", errors="ignore"))
    if ext in (".txt", ".md"):
        return content_bytes.decode("utf-8", errors="ignore").strip()
    raise ValueError(f"Unsupported resume extension '{ext}'. Use .pdf, .docx, or .tex.")


def extract_skills(text: str) -> List[str]:
    found: List[str] = []
    seen_lower: set[str] = set()
    for skill in COMMON_SKILLS:
        # Word-boundary tolerant for symbols like C++, C#, Node.js
        escaped = re.escape(skill)
        pattern = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
        if re.search(pattern, text, re.I):
            low = skill.lower()
            if low not in seen_lower:
                # Normalize duplicate casing variants
                if low == "llms" and "llm" in seen_lower:
                    continue
                if low == "scikit-learn" and "scikit-learn" in seen_lower:
                    continue
                seen_lower.add(low)
                found.append(skill)
    return found


def estimate_years_experience(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:hands[- ]on\s+)?experience", text, re.I)
    if m:
        val = float(m.group(1))
        if 0 <= val <= 40:
            return val
    years = [int(y) for y in re.findall(r"\b(20\d{2}|199\d)\b", text)]
    if len(years) >= 2:
        span = max(years) - min(years)
        if 0 < span <= 35:
            return float(span)
    return None


def split_sections(text: str) -> Dict[str, List[str]]:
    sections: Dict[str, List[str]] = {"header": [], "summary": [], "skills": [], "experience": [], "projects": [], "education": [], "certifications": [], "other": []}
    current = "header"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        cleaned_hdr = re.sub(r"[:\-_]+$", "", line).strip()
        matched_sec = None
        if len(cleaned_hdr) <= 32:
            for sec, rx in SECTION_HEADERS.items():
                if rx.match(cleaned_hdr):
                    matched_sec = sec
                    break
        if matched_sec:
            current = matched_sec
            continue
        sections[current].append(line)
    return sections


def parse_resume(filename: str, content_bytes: bytes) -> Dict[str, Any]:
    raw_text = extract_raw_text(filename, content_bytes)
    if not raw_text.strip():
        raise ValueError("Could not extract any readable text from the uploaded resume.")

    sanitized_text, redaction_report = redact_text(raw_text, strip_ctc=True, strip_address=True)
    sections = split_sections(sanitized_text)
    skills = extract_skills(sanitized_text)
    yoe_est = estimate_years_experience(sanitized_text)

    # Drop line 0-2 if they look like personal contact header lines with only redacted tokens
    summary_lines = [
        ln for ln in sections["summary"]
        if "[REDACTED_ADDRESS]" not in ln
    ]
    exp_bullets = [ln for ln in sections["experience"] if ln][:35]
    proj_bullets = [ln for ln in sections["projects"] if ln][:25]
    edu_lines = [ln for ln in sections["education"] if ln][:10]

    sanitized_json = {
        "pii_redacted": True,
        "source_filename": Path(filename).name,
        "skills": skills,
        "years_experience_estimate": yoe_est,
        "summary": " ".join(summary_lines)[:1200],
        "experience_bullets": exp_bullets,
        "project_bullets": proj_bullets,
        "education": edu_lines,
        "sanitized_text": sanitized_text[:12000],
    }

    return {
        "resume_filename": Path(filename).name,
        "resume_raw_text": raw_text,
        "resume_sanitized_json": sanitized_json,
        "pii_redaction_report": redaction_report,
    }
