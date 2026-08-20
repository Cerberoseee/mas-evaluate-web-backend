// Shared types mirroring the backend's response shapes, which in turn
// mirror mas_evaluate_pipeline's pydantic models (models.py, reporting.py).

export interface ManifestSummary {
  name: string
  dataset_name: string
  dataset_split: string
  selection_strategy: string
  created_at: string
  task_count: number
}

export interface TaskInstance {
  instance_id: string
  repo: string
  base_commit: string | null
  problem_statement: string
  version: string | null
  hints_text: string | null
  fail_to_pass: string[]
  pass_to_pass: string[]
  environment_setup_commit: string | null
  metadata: Record<string, unknown>
}

export interface ManifestDetail {
  dataset_name: string
  dataset_split: string
  created_at: string
  selection_strategy: string
  tasks: TaskInstance[]
}

export interface RunListItem {
  key: string
  run_id: string
  arm: string
  instance_id: string
  repeat_index: number
  status: string
  failure_class: string
  duration_seconds: number
  started_at: string
  completed_at: string | null
  grade_status: string
  resolved: boolean | null
  total_tokens: number
  total_steps: number
  tool_calls: number
  tool_failures: number
}

export interface TelemetrySummary {
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
  total_steps: number
  tool_calls: number
  tool_failures: number
  retries: number
  escalations: number
  messages: number
  handoffs: number
  extra: Record<string, unknown>
}

export interface GradeResult {
  resolved: boolean | null
  status: string
  details: Record<string, unknown>
  graded_at: string | null
}

export interface RunRecord {
  run_id: string
  arm: string
  instance_id: string
  repeat_index: number
  status: string
  failure_class: string
  note: string
  started_at: string
  completed_at: string | null
  duration_seconds: number
  workspace_dir: string
  run_dir: string
  prompt_path: string
  patch_path: string | null
  stdout_path: string | null
  stderr_path: string | null
  telemetry_path: string | null
  result_path: string | null
  grade_path: string | null
  prompt_sha256: string
  telemetry: TelemetrySummary
  grade: GradeResult
}

export interface RunDetail {
  record: RunRecord
  patch: string | null
  stdout: string | null
  stderr: string | null
  telemetry_detail: Record<string, unknown> | null
  result: Record<string, unknown> | null
}

export interface ReportRow {
  arm: string
  runs: number
  graded_runs: number
  resolved_runs: number
  resolved_rate: number
  avg_duration_seconds: number
  avg_total_tokens: number
  avg_steps: number
  avg_tool_calls: number
  avg_tool_failures: number
}

export interface PairedDelta {
  instance_id: string
  repeat_index: number
  base_arm: string
  compare_arm: string
  resolved_delta: number
  token_delta: number
  latency_delta: number
  step_delta: number
}

export interface ReportSummaryResponse {
  summary: ReportRow[]
  paired_deltas: PairedDelta[]
  source: 'cached_report' | 'computed_live'
}

export interface PipelineJob {
  id: string
  command: string[]
  display_command: string
  cwd: string
  status: 'pending' | 'running' | 'success' | 'failed' | 'cancelled'
  created_at: string
  started_at: string | null
  finished_at: string | null
  return_code: number | null
  line_count: number
}

export interface PipelineJobDetail extends PipelineJob {
  lines: string[]
}

export type RuntimeName = 'centralized' | 'decentralized'
export type MonitorStatus = 'idle' | 'running' | 'completed' | 'failed' | 'stale'

export interface MonitorAgent {
  name: string
  role: string
  active: boolean
}

export interface MonitorMessage {
  id: string
  timestamp: string
  source: string
  content: string
  type: 'message' | 'tool_call' | 'tool_result' | 'handoff'
}

export interface DataEntry {
  path: string
  name: string
  kind: 'directory' | 'file'
  size: number | null
  modified_at: string | null
}

export interface DataFileContent {
  path: string
  size: number
  modified_at: string
  mime_type: string
  binary: boolean
  truncated: boolean
  content: string | null
}

export interface EngineerLogSummary {
  name: string
  turn: number
  size: number
  modified_at: string
}

export interface EngineerToolCall {
  name: string
  arguments: string
}

export interface EngineerLogEntry {
  role: string
  content: string
  tool_calls: EngineerToolCall[]
}

export interface EngineerLogDetail extends EngineerLogSummary {
  exit_status: string
  cost: number | null
  api_calls: number | null
  entries: EngineerLogEntry[]
  truncated: boolean
}

export interface RuntimeJob extends PipelineJob {
  last_line: string | null
  lines?: string[]
  history_run_id: string | null
}


export interface UsageMetrics {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  llm_calls: number
  autogen_calls: number
  engineer_calls: number
  elapsed_seconds: number
  average_latency_seconds: number | null
  last_latency_seconds: number | null
  started_at: string | null
  finished_at: string | null
}

export interface ChangeFile {
  path: string
  previous_path: string | null
  status: 'added' | 'modified' | 'deleted' | 'renamed' | 'copied' | 'changed'
  additions: number
  deletions: number
}

export interface ChangeCommit {
  sha: string
  subject: string
  author: string
  authored_at: string
}

export interface RuntimeChanges {
  available: boolean
  source: 'working_tree' | 'latest_commit' | 'none'
  workspace: string | null
  files: ChangeFile[]
  file_count: number
  additions: number
  deletions: number
  diff: string
  truncated: boolean
  commit: ChangeCommit | null
  message: string | null
}

export interface RuntimeHistoryRun {
  id: string
  runtime: RuntimeName
  prompt: string
  status: 'pending' | 'running' | 'success' | 'failed' | 'cancelled' | 'interrupted'
  parent_run_id: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  job_id: string | null
  return_code: number | null
  session_name: string
  usage: UsageMetrics | null
  changes: {
    available: boolean
    source: 'working_tree' | 'latest_commit' | 'none'
    files: ChangeFile[]
    file_count: number
    additions: number
    deletions: number
    truncated: boolean
    commit: ChangeCommit | null
    message: string | null
  } | null
  data_size_bytes: number
  error: string | null
}

export interface RuntimeHistoryResponse {
  selected_run_id: string | null
  runs: RuntimeHistoryRun[]
}

export interface MonitorState {
  runtime: RuntimeName
  runtime_root: string
  session: string | null
  status: MonitorStatus
  active_agent: string | null
  agents: MonitorAgent[]
  messages: MonitorMessage[]
  usage: UsageMetrics
  data_root: string
  data_entries: DataEntry[]
  engineer_logs: EngineerLogSummary[]
  updated_at: string | null
  history_run_id: string | null
  runtime_job: RuntimeJob | null
}
