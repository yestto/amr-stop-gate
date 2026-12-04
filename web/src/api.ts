export type View = 'overview' | 'evidence' | 'retests';
export type Decision = 'PASS' | 'BLOCK' | 'HOLD';

interface MotionInterval {
  sample_window_s: [number, number];
  lower_travel_m: number;
  above_rest: boolean;
}

export interface ReviewSummary {
  id: string;
  title: string;
  created_at: string | null;
  example: boolean;
}

interface Run {
  stop_source?: {
    status: 'MET' | 'MISSED' | 'INCONCLUSIVE';
    reason: string;
    selected?: string;
    sequence?: number;
    software_mps_at_selection?: number;
    applied_mps_at_selection?: number;
    response_bounds_s?: [number, number];
    motion_evidence?: { before: MotionInterval | null; after: MotionInterval | null };
  };
  build: string;
  status: string;
  minimum_sampled_clearance_m?: number;
  reference_to_stop_command_s?: number;
  post_command_forward_travel_m?: number;
  files_sha256: Record<string, string>;
}

export interface ReviewResult {
  required_stop_source?: string;
  stopping_decision?: Decision;
  decision: Decision;
  scenario: string;
  tool_version: string;
  requirement_id: string;
  requirement_revision: string;
  reasons: string[];
  policy_sha256: string;
  limits: { min_clearance_m: number; max_clearance_loss_m: number; max_request_delay_s: number };
  runs: { baseline: Run; candidate: Run };
  clearance_loss_breakdown_m: { total_sampled_clearance_loss: number; extra_travel_before_stop_command: number } | null;
}

export interface RetestPlan {
  decision: 'RETEST' | 'REVIEW' | 'UNCHANGED';
  changes: Record<string, string>;
  unmapped_changes: string[];
  requirements: Array<{
    id: string;
    statement: string;
    status: 'RETEST' | 'REVIEW' | 'UNCHANGED';
    reason: string;
    changed_dependencies: string[];
    checks: Array<{ id: string; environment: string; procedure: string }>;
  }>;
  stopping_review: { check_id: string; result_sha256: string; decision: Decision };
}

export interface Review {
  review: ReviewSummary;
  result: ReviewResult;
  retest: RetestPlan | null;
  files: string[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body: { detail?: string } = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `The workspace returned HTTP ${response.status}.`);
  }
  return response.json();
}

export const reviewIndex = (signal: AbortSignal) =>
  request<{ reviews: ReviewSummary[]; tool_version: string; navigation_report?: string | null; navigation_release?: string | null }>('/api/reviews', { signal });

export const openReview = (id: string, signal: AbortSignal) =>
  request<Review>(`/api/reviews/${encodeURIComponent(id)}`, { signal });

export const createReview = (body: FormData) => request<{ id: string }>('/api/reviews', { method: 'POST', body });

export const reviewFiles = (id: string, file: string) =>
  `/api/reviews/${encodeURIComponent(id)}/evidence/${file.split('/').map(encodeURIComponent).join('/')}`;

export const downloadReview = (id: string) => `/api/reviews/${encodeURIComponent(id)}/download`;
