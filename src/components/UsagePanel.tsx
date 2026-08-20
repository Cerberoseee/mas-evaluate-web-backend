import type { UsageMetrics } from '../types'

const EMPTY_USAGE: UsageMetrics = {
  prompt_tokens: 0,
  completion_tokens: 0,
  total_tokens: 0,
  llm_calls: 0,
  autogen_calls: 0,
  engineer_calls: 0,
  elapsed_seconds: 0,
  average_latency_seconds: null,
  last_latency_seconds: null,
  started_at: null,
  finished_at: null,
}

function tokens(value: number): string {
  return new Intl.NumberFormat(undefined, { notation: value >= 10_000 ? 'compact' : 'standard' }).format(value)
}

function duration(value: number | null): string {
  if (value === null) return '—'
  if (value < 60) return `${value.toFixed(value < 10 ? 2 : 1)}s`
  const minutes = Math.floor(value / 60)
  const seconds = Math.round(value % 60)
  return `${minutes}m ${seconds}s`
}

export default function UsagePanel({ usage }: { usage: UsageMetrics | undefined }) {
  const current = usage ?? EMPTY_USAGE
  return (
    <section className="usage-panel" aria-labelledby="usage-title">
      <div className="usage-heading">
        <div>
          <h2 id="usage-title">Live usage</h2>
          <span>AutoGen and Engineer mini-agent totals</span>
        </div>
        <span className="usage-live-dot" aria-label="Updates in real time" />
      </div>
      <div className="usage-metrics">
        <div className="usage-metric primary">
          <span>Total tokens</span>
          <strong title={current.total_tokens.toLocaleString()}>{tokens(current.total_tokens)}</strong>
        </div>
        <div className="usage-metric">
          <span>Input</span>
          <strong title={current.prompt_tokens.toLocaleString()}>{tokens(current.prompt_tokens)}</strong>
        </div>
        <div className="usage-metric">
          <span>Output</span>
          <strong title={current.completion_tokens.toLocaleString()}>{tokens(current.completion_tokens)}</strong>
        </div>
        <div className="usage-metric" title="Average time from agent dispatch to its LLM response; includes turn setup and tool-related work.">
          <span>Avg turn latency</span>
          <strong>{duration(current.average_latency_seconds)}</strong>
        </div>
        <div className="usage-metric" title="Latest measured agent dispatch-to-response time.">
          <span>Last turn latency</span>
          <strong>{duration(current.last_latency_seconds)}</strong>
        </div>
        <div className="usage-metric">
          <span>Run elapsed</span>
          <strong>{duration(current.elapsed_seconds)}</strong>
        </div>
        <div className="usage-metric">
          <span>LLM calls</span>
          <strong>{current.llm_calls}</strong>
        </div>
      </div>
    </section>
  )
}
