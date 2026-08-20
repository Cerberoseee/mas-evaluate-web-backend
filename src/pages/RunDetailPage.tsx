import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useRunIds } from '../RunIdContext'
import { DiffView } from '../components/DiffView'
import { ResolvedPill, StatusPill } from '../components/StatusPill'
import type { RunDetail } from '../types'

export default function RunDetailPage() {
  const { arm, instanceId, repeatIndex } = useParams<{
    arm: string
    instanceId: string
    repeatIndex: string
  }>()
  const { selectedRunId } = useRunIds()
  const [detail, setDetail] = useState<RunDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState<'patch' | 'stdout' | 'stderr' | 'telemetry' | 'grade'>('patch')

  useEffect(() => {
    if (!selectedRunId || !arm || !instanceId || repeatIndex === undefined) return
    setLoading(true)
    setError(null)
    api
      .getRunDetail(selectedRunId, arm, instanceId, Number(repeatIndex))
      .then(setDetail)
      .catch((err) => setError(String(err)))
      .finally(() => setLoading(false))
  }, [selectedRunId, arm, instanceId, repeatIndex])

  if (!selectedRunId) return <p className="muted">Select a run id first.</p>
  if (loading) return <p className="muted">Loading run detail…</p>
  if (error) return <p className="error-text">{error}</p>
  if (!detail) return null

  const { record } = detail

  return (
    <div>
      <p>
        <Link to="/runs">&larr; back to runs</Link>
      </p>
      <h1 className="page-title">
        {record.instance_id} <span className="muted">/ {record.arm} / repeat {record.repeat_index}</span>
      </h1>
      <p className="page-subtitle">
        <StatusPill value={record.status} /> &nbsp;
        <ResolvedPill resolved={record.grade.resolved} /> &nbsp;
        failure class: <code>{record.failure_class}</code>
      </p>

      <div className="panel">
        <h2>Overview</h2>
        <div className="kv-grid">
          <div className="kv-card">
            <div className="kv-label">Duration</div>
            <div className="kv-value">{record.duration_seconds.toFixed(1)}s</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Total tokens</div>
            <div className="kv-value">{record.telemetry.total_tokens.toLocaleString()}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Messages</div>
            <div className="kv-value">{record.telemetry.messages}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Handoffs</div>
            <div className="kv-value">{record.telemetry.handoffs}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Tool calls</div>
            <div className="kv-value">{record.telemetry.tool_calls}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Tool failures</div>
            <div className="kv-value">{record.telemetry.tool_failures}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Escalations</div>
            <div className="kv-value">{record.telemetry.escalations}</div>
          </div>
          <div className="kv-card">
            <div className="kv-label">Grade status</div>
            <div className="kv-value">{record.grade.status}</div>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="filters-bar" style={{ marginBottom: '0.75rem' }}>
          {(['patch', 'stdout', 'stderr', 'telemetry', 'grade'] as const).map((key) => (
            <button
              key={key}
              className={`button ${tab === key ? '' : 'secondary'}`}
              onClick={() => setTab(key)}
            >
              {key}
            </button>
          ))}
        </div>

        {tab === 'patch' &&
          (detail.patch ? <DiffView diff={detail.patch} /> : <p className="muted">No patch produced.</p>)}

        {tab === 'stdout' &&
          (detail.stdout ? <pre className="log-viewer">{detail.stdout}</pre> : <p className="muted">No stdout captured.</p>)}

        {tab === 'stderr' &&
          (detail.stderr ? <pre className="log-viewer">{detail.stderr}</pre> : <p className="muted">No stderr captured.</p>)}

        {tab === 'telemetry' &&
          (detail.telemetry_detail ? (
            <pre className="log-viewer">{JSON.stringify(detail.telemetry_detail, null, 2)}</pre>
          ) : (
            <p className="muted">No telemetry file found.</p>
          ))}

        {tab === 'grade' && (
          <pre className="log-viewer">{JSON.stringify(record.grade, null, 2)}</pre>
        )}
      </div>
    </div>
  )
}
