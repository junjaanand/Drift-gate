export interface LedgerCounts {
  emitted: number;
  delivered: number;
  quarantined: number;
  held: number;
  processing: number;
  received: number;
  dead: number;
  consumer_applied: number;
  consumer_revenue_cents: number;
}

export interface WorkspaceSettings {
  autonomy_level: "L0" | "L1" | "L2" | "L3";
  llm_enabled: boolean;
  llm_spent_micros: number;
  llm_budget_micros: number;
}

export interface OverviewResponse {
  workspace_id: string;
  settings?: WorkspaceSettings;
  ledger: LedgerCounts;
  heal_cases: {
    open: number;
    resolved: number;
  };
}

export interface EventItem {
  id: string;
  external_id: string | null;
  event_type: string | null;
  status: string;
  attempts: number;
  ordering_key: string | null;
  adapter_version_id: string | null;
  error: { kind?: string; message?: string; failed_field?: string } | null;
  received_at: string | null;
  delivered_at: string | null;
}

export interface EventDetail extends EventItem {
  raw_body: string;
  parsed: Record<string, unknown> | null;
  canonical: Record<string, unknown> | null;
  timeline: Array<{ at: string; kind: string; detail: Record<string, unknown> }>;
}

export interface HealCaseSummary {
  id: string;
  source_id: string;
  event_type: string;
  state: string;
  risk_tier: string | null;
  resolver_path: string | null;
  iteration: number;
  drained: number;
  drain_total: number;
  opened_at: string | null;
  resolved_at: string | null;
}

export interface DocAnalysisInfo {
  checked_url: string | null;
  top_chunks: string[];
  declared_changes: Array<{ kind: string; from: string; to: string; note: string }>;
  agrees: boolean;
  docs_mismatch: boolean;
  error: string | null;
}

export interface RedactionInfo {
  changes: Array<{ path: string; before: string; after: string }>;
  redacted_sample: Record<string, unknown>;
}

export interface PRBundleInfo {
  mode: "github_pr" | "local_preview";
  outbox_status: string;
  branch: string;
  title: string;
  replay_report_md: string;
  mapping_path: string;
  adapter_path: string;
  tests_path: string;
}

export interface HealCaseDetail extends HealCaseSummary {
  workspace_id: string;
  llm_spent_micros?: number;
  escalation_reason: string | null;
  affected_count: number;
  doc_analysis?: DocAnalysisInfo | null;
  redaction?: RedactionInfo | null;
  pr_bundle?: PRBundleInfo | null;
  llm_calls?: Array<{
    id: string;
    role: string;
    model: string;
    ok?: boolean;
    error?: string | null;
    tokens_in: number;
    tokens_out: number;
    cost_micros: number;
    latency_ms: number;
    cache_hit: boolean;
    request_redacted: { user_payload?: string };
    response?: Record<string, unknown>;
  }>;
  steps: Array<{
    seq: number;
    node: string;
    status: string;
    summary: string | null;
    output?: Record<string, unknown> | null;
    error: string | null;
    started_at: string | null;
    finished_at: string | null;
  }>;
  drift_report: {
    fingerprint: string;
    missing_fields: Array<{ field: string; expected_paths: string[] }>;
    type_changed?: Array<{ field: string; path: string; observed_type: string }>;
    added_paths: Array<{ path: string; type: string; sample: unknown }>;
  } | null;
  evidence: Record<
    string,
    {
      origin: string;
      matched_path: string;
      score: number;
      margin: number;
      signals: Record<string, number | string>;
    }
  >;
  candidate: {
    id: string;
    version_no: number;
    origin: string;
    status: string;
    mapping: {
      dsl: string;
      fields: Record<string, { from: string[]; transforms?: Array<Record<string, unknown>> }>;
    };
    rendered_code?: string | null;
    rendered_tests?: string | null;
    patch_diff?: string;
    pr_url?: string | null;
    verification: {
      hard_passed: boolean;
      risk_tier: string;
      risk_reasons: string[];
      coverage: { payloads: number; mapped_ok: number };
      checks: Array<{
        id: string;
        result: string;
        detail?: string;
        coverage?: number;
        golden?: { samples: number; identical: number };
      }>;
      sandbox: { wall_ms: number };
      sample_pairs: Array<{ raw: Record<string, unknown>; canonical: Record<string, unknown> | null }>;
    } | null;
  } | null;
}

export interface SourceTemplate {
  id: string;
  label: string;
  source_name: string;
  event_type: string;
  ordering_key_paths: string[];
  canonical_schema: Record<string, unknown>;
  baseline_mapping: Record<string, unknown>;
  sample_v1: Record<string, unknown>;
  sample_drifted: Record<string, unknown>;
}

export interface WorkspaceSource {
  id: string;
  name: string;
  ingest_path: string;
  destination_url: string;
  ordering_mode: string;
  ordering_key_paths: string[];
  signing_secret: string;
  event_types: string[];
}

export interface SinkDelivery {
  id: string;
  at: string | null;
  subject: string;
  detail: {
    event_id?: string;
    healed?: boolean;
    adapter_version?: string;
    replay?: boolean;
    canonical?: Record<string, unknown>;
  };
}
