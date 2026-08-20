import type {
  DataFileContent,
  EngineerLogDetail,
  ManifestDetail,
  ManifestSummary,
  MonitorState,
  PipelineJob,
  PipelineJobDetail,
  ReportSummaryResponse,
  RunDetail,
  RunListItem,
  RuntimeChanges,
  RuntimeHistoryResponse,
  RuntimeHistoryRun,
  RuntimeJob,
} from './types'

const BASE = import.meta.env.VITE_API_BASE ?? 'api'

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`)
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    throw new Error(`GET ${path} failed: ${res.status} ${body}`)
  }
  return res.json() as Promise<T>
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(`POST ${path} failed: ${res.status} ${text}`)
  }
  return res.json() as Promise<T>
}

async function deleteJson<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { method: 'DELETE' })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(`DELETE ${path} failed: ${res.status} ${text}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => getJson<{ status: string; pipeline_root: string; pipeline_root_exists: boolean }>('/health'),

  listRunIds: () => getJson<string[]>('/run-ids'),

  listManifests: () => getJson<ManifestSummary[]>('/manifests'),
  getManifest: (name: string) => getJson<ManifestDetail>(`/manifests/${encodeURIComponent(name)}`),

  listRuns: (
    runId: string,
    filters: { arm?: string; status?: string; instance_id?: string; resolved?: boolean } = {},
  ) => {
    const params = new URLSearchParams()
    if (filters.arm) params.set('arm', filters.arm)
    if (filters.status) params.set('status', filters.status)
    if (filters.instance_id) params.set('instance_id', filters.instance_id)
    if (filters.resolved !== undefined) params.set('resolved', String(filters.resolved))
    const query = params.toString()
    return getJson<RunListItem[]>(`/runs/${encodeURIComponent(runId)}${query ? `?${query}` : ''}`)
  },

  getRunDetail: (runId: string, arm: string, instanceId: string, repeatIndex: number) =>
    getJson<RunDetail>(
      `/runs/${encodeURIComponent(runId)}/${encodeURIComponent(arm)}/${encodeURIComponent(instanceId)}/${repeatIndex}`,
    ),

  getReportSummary: (runId: string) => getJson<ReportSummaryResponse>(`/reports/${encodeURIComponent(runId)}/summary`),
  getReportMarkdown: (runId: string) => getJson<{ markdown: string }>(`/reports/${encodeURIComponent(runId)}/markdown`),

  runPipelineCommand: (subcommand: string, args: Record<string, string>) =>
    postJson<PipelineJob>('/pipeline/run', { subcommand, args }),

  listPipelineJobs: () => getJson<PipelineJob[]>('/pipeline/jobs'),
  getPipelineJob: (jobId: string) => getJson<PipelineJobDetail>(`/pipeline/jobs/${jobId}`),
  cancelPipelineJob: (jobId: string) => postJson<{ cancelled: boolean }>(`/pipeline/jobs/${jobId}/cancel`, {}),

  streamPipelineJobUrl: (jobId: string) => `${BASE}/pipeline/jobs/${jobId}/stream`,

  getMonitor: (runtime: 'centralized' | 'decentralized') =>
    getJson<MonitorState>(`/monitor/${runtime}`),
  getMonitorChanges: (runtime: 'centralized' | 'decentralized') =>
    getJson<RuntimeChanges>(`/monitor/${runtime}/changes`),
  getMonitorFile: (runtime: 'centralized' | 'decentralized', path: string) => {
    const params = new URLSearchParams({ path })
    return getJson<DataFileContent>(`/monitor/${runtime}/file?${params.toString()}`)
  },
  getEngineerLog: (runtime: 'centralized' | 'decentralized', name: string) =>
    getJson<EngineerLogDetail>(`/monitor/${runtime}/engineer-logs/${encodeURIComponent(name)}`),
  startRuntime: (runtime: 'centralized' | 'decentralized', prompt: string) =>
    postJson<RuntimeJob>(`/monitor/${runtime}/run`, { prompt }),
  getRuntimeJob: (runtime: 'centralized' | 'decentralized') =>
    getJson<RuntimeJob | null>(`/monitor/${runtime}/job`),
  cancelRuntimeJob: (runtime: 'centralized' | 'decentralized', jobId: string) =>
    postJson<{ cancelled: boolean }>(`/monitor/${runtime}/jobs/${jobId}/cancel`, {}),
  getRuntimeHistory: (runtime: 'centralized' | 'decentralized') =>
    getJson<RuntimeHistoryResponse>(`/monitor/${runtime}/history`),
  getRuntimeHistoryRun: (runtime: 'centralized' | 'decentralized', runId: string) =>
    getJson<RuntimeHistoryRun>(`/monitor/${runtime}/history/${encodeURIComponent(runId)}`),
  selectRuntimeHistory: (runtime: 'centralized' | 'decentralized', runId: string) =>
    postJson<RuntimeHistoryRun>(`/monitor/${runtime}/history/${encodeURIComponent(runId)}/select`, {}),
  deleteRuntimeHistory: (runtime: 'centralized' | 'decentralized', runId: string) =>
    deleteJson<{ deleted: true; id: string; selected_run_id: string | null }>(
      `/monitor/${runtime}/history/${encodeURIComponent(runId)}`,
    ),
  streamMonitorUrl: (runtime: 'centralized' | 'decentralized') =>
    `${BASE}/monitor/${runtime}/stream`,
  prepareNewRuntimeRun: (runtime: 'centralized' | 'decentralized') =>
    postJson<{ selected_run_id: null }>(`/monitor/${runtime}/history/new`, {}),
}
