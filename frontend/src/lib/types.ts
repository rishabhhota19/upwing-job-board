export interface DimensionScores {
  role_title_fit?: number;
  core_skills_overlap?: number;
  experience_alignment?: number;
  location_mode_fit?: number;
  project_domain_evidence?: number;
}

export interface JobItem {
  job_id: string;
  source: string;
  title: string;
  company: string;
  location_badge: string | null;
  location_jd_caveat: string | null;
  exp_badge: string | null;
  exp_title_min: number | null;
  exp_title_max: number | null;
  exp_body_min: number | null;
  exp_body_max: number | null;
  salary_text: string | null;
  posted_age_raw: string | null;
  posted_age_days: number | null;
  is_promoted: boolean;
  apply_url: string;
  jd_preview: string;
  status: string;
  user_notes: string;
  applied_date: string | null;
  sync_pending: boolean;
  score_total: number | null;
  score_base: number | null;
  preference_delta: number | null;
  dimensions: DimensionScores;
  matched_skills: string[];
  missing_skills: string[];
  evidence_quotes: string[];
  risk_flags: string[];
  applied_rule_ids: string[];
  no_fake_skills_verified: boolean;
  model_used: string | null;
  first_seen_run_id?: string | null;
  is_new_latest?: boolean;
  updated_at: string;
}

export interface LearnedRule {
  rule_id: string;
  rule_type: string;
  pattern: string;
  delta: number;
  confidence: number;
  enabled: boolean;
  source_job_ids: string[];
  triggered_count: number;
  user_edited: boolean;
  updated_at: string;
}

export interface ProfileResponse {
  has_resume: boolean;
  has_expectations: boolean;
  resume_filename: string | null;
  sanitized_preview: {
    pii_redacted: boolean;
    skills: string[];
    years_experience_estimate: number | null;
    summary: string;
    experience_bullets: string[];
    project_bullets: string[];
    education: string[];
    sanitized_text: string;
  } | null;
  pii_redaction_report: Record<string, number> | null;
  expectations: {
    target_roles: string[];
    locations: string[];
    work_modes: string[];
    years_experience: number;
    yoe_upper_buffer: number;
    current_ctc_lpa: number | string | null;
    expected_ctc_lpa: number | string | null;
    notice_period_days: number | null;
    included_titles: string[];
    excluded_titles: string[];
    max_job_age_days: number;
    max_jd_reads_per_run: number;
    max_serpapi_calls_per_run: number;
  } | null;
}

export interface ModelProbeResult {
  model: string;
  status: string;
  invoke_ms?: number;
  bind_tools_ms?: number;
  bind_tools_ok?: boolean;
  structured_ok?: boolean;
  content_type?: string;
  content_is_list?: boolean;
  error?: string;
}

export interface ModelPolicy {
  ok: boolean;
  probed_at?: string;
  primary_model?: string | null;
  scoring_model?: string | null;
  fallback_chain?: string[];
  total_live_models?: number;
  google_api_key_shadow_warning?: boolean;
  results?: ModelProbeResult[];
  error?: string;
}

export interface SettingsStatus {
  gemini_key: "SET" | "MISSING";
  gemini_source: string;
  google_api_key_shadow_warning: boolean;
  serpapi_key: "SET" | "MISSING";
  service_account_json: "SET" | "MISSING";
  service_account_email: string | null;
  oauth_client_json: "SET" | "MISSING";
  oauth_client_type: "web" | "installed" | null;
  oauth_connected: boolean;
  oauth_redirect_uri: string;
  google_auth_mode: "oauth" | "oauth_pending" | "service_account" | "none";
  google_sheet_id: "SET" | "MISSING";
  sheets_ready: boolean;
  secrets_dir: string;
  data_dir: string;
  xlsx_mirror_path: string;
  model_policy: ModelPolicy | null;
  model_cooldowns_sec: Record<string, number>;
}

export interface TraceEvent {
  event: string;
  data: Record<string, unknown>;
}

export interface AgentCard {
  agent_id: string;
  name: string;
  version: string;
  description: string;
  runtime: { framework: string; version: string; model_tier: string };
  tools: string[];
  guardrails: Record<string, unknown>;
}

export interface OptimizerSnapshot {
  run_id: string | null;
  headline_options: string[];
  verified_key_skills: string[];
  summary_suggestions: string[];
  recurring_jd_gaps: { skill: string; count: number; note?: string }[];
  created_at: string;
}

export type ReasonCode =
  | "wrong_role"
  | "too_senior"
  | "wrong_location"
  | "agency_spam"
  | "low_fit"
  | "excluded_company"
  | "other";
