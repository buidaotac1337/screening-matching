/** Kiểu dữ liệu trả về từ API (SPEC §4G). Chỉ khai báo các trường UI dùng. */

/** Trạng thái phiên demo (`GET /demo/status`). */
export interface DemoStatus {
  mode: "replay" | "llm";
  started: boolean;
  paused: boolean;
  speed: number;
  sim_time: string;
  elapsed_s: number;
  actions_applied: number;
  actions_total: number;
  next_action: { at_s: number; kind: string; ref: string } | null;
  plan: { jd_id: string; flaky_cv: string; broken_cv: string };
  rescore: Rescore | null;
  workers_alive: number;
}

/** Kết quả bước đổi trọng số. */
export interface Rescore {
  jds: number;
  rescore_ms: number;
  extraction_jobs_added: number;
  weights: Record<string, number>;
}

/** Một process BPMN (`GET /processes`). */
export interface ProcessInfo {
  key: string;
  name: string;
}

/** Bộ đếm theo nút (`GET /processes/{key}/stats`). */
export interface ProcessStats {
  key: string;
  instances: Record<string, number>;
  nodes: Record<string, Record<string, number>>;
}

/** Instance đang đứng tại một nút. */
export interface NodeInstance {
  id: string;
  business_key: string | null;
  status: string;
  variables: Record<string, unknown>;
  job: { id: string; status: string; retries: number; error: string | null } | null;
}

/** JD trong danh sách. */
export interface JdSummary {
  jd_id: string;
  title: string | null;
  seniority: string | null;
  location: string | null;
  cap: number;
  status: string;
  topk_rows: number;
}

/** CV trong danh sách. */
export interface CvSummary {
  doc_id: string;
  mime: string;
  submitted_at: string;
  has_ir: boolean;
}

/** Một tầng phễu. */
export interface FunnelTier {
  tier: string;
  label: string;
  count: number;
  ms: number | null;
}

/** Hồ sơ phễu của một JD. */
export interface FunnelProfile {
  jd_id: string;
  tiers: FunnelTier[];
  lazy: Record<string, number>;
  lazy_cap: number;
}

/** Điểm thành phần của một cặp. */
export interface Components {
  must_have?: number;
  nice_to_have?: number;
  years?: number;
  seniority?: number;
  location?: number;
  gate?: number;
  matched_must?: string[];
  missing_must?: string[];
  evidence?: Record<string, string[]>;
}

/** Shortlist 1–N. */
export interface Candidates {
  jd_id: string;
  k: number;
  pending_extractions: number;
  items: { cv_id: string; score: number; components: Components }[];
}

/** Danh tính (chỉ màn duyệt, có audit). */
export interface Identity {
  full_name?: string | null;
  birth_year?: number | null;
  gender?: string | null;
  email?: string | null;
  phone?: string | null;
}

/** Một kỹ năng thô đã chuẩn hóa. */
export interface RawSkill {
  raw: string;
  id: string | null;
  method: string;
  score: number;
}

/** Dữ liệu màn "Theo dấu một CV". */
export interface Trace {
  cv_id: string;
  mime: string;
  submitted_at: string;
  text: { text: string; parser_version: string } | null;
  extraction: {
    run_id: string;
    valid: boolean;
    tokens_in: number;
    tokens_cached: number;
    tokens_out: number;
    errors: Record<string, string[]>;
  } | null;
  ir: { ir: Record<string, unknown> & { skills_raw?: RawSkill[] }; run_id: string } | null;
  stages: { stage: string; key: string; dirty: boolean }[];
  ground_truth: Record<string, unknown> | null;
}

/** N–1 trực tiếp. */
export interface CvJobs {
  cv_id: string;
  items: { jd_id: string; score: number }[];
}

/** Cặp phân bổ. */
export interface Pair {
  cv_id: string;
  jd_id: string;
  score: number;
}

/** Trạng thái một đợt M–N. */
export interface AssignmentJob {
  batch_id: string;
  status: "running" | "done" | "failed";
  solver?: string;
  objective?: number;
  assigned?: number;
  wall_ms?: number;
  gap?: number | null;
  error?: string;
  pairs?: Pair[];
}

/** User task. */
export interface UserTask {
  id: string;
  node_id: string;
  name: string;
  created_at: string;
  process_key: string;
  variables: Record<string, unknown>;
  outcome: Record<string, unknown> | null;
}

/** Số đo màn Vận hành. */
export interface OpsMetrics {
  queues: {
    sim_time: string;
    topics: Record<string, Record<string, number>>;
    dead_letter: { job_id: string; topic: string; error: string | null; business_key: string }[];
    extract_per_sim_min: number;
  } | null;
  backfill: { cvs_without_ir: number; rate_cv_per_min: number; eta_h: number | null };
  llm: { cv_per_min: number; output_tok_per_s: number };
  cache: { lazy_pending: number; lazy_oldest_enqueued_at: string | null };
  gpu: { temperature_c: number | null; clock_mhz: number | null; note: string };
  api: { requests: number; p50_ms: number | null; p95_ms: number | null };
  bias: Record<string, unknown> | null;
  manifest_hash: string | null;
}
