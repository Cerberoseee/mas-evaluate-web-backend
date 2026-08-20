import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useRunIds } from '../RunIdContext'
import { ResolvedPill, StatusPill } from '../components/StatusPill'
import type { RunListItem } from '../types'

export default function RunsPage() {
  const { selectedRunId } = useRunIds()
  const navigate = useNavigate()
  const [runs, setRuns] = useState<RunListItem[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [arm, setArm] = useState('')
  const [status, setStatus] = useState('')
  const [instanceId, setInstanceId] = useState('')
  const [resolvedFilter, setResolvedFilter] = useState('')

  useEffect(() => {
    if (!selectedRunId) return
    setLoading(true)
    setError(null)
    api
      .listRuns(selectedRunId, {
        arm: arm || undefined,
        status: status || undefined,
        instance_id: instanceId || undefined,
        resolved: resolvedFilter ? resolvedFilter === 'true' : undefined,
      })
      .then(setRuns)
      .catch((err) => setError(String(err)))
      .finally(() => setLoading(false))
  }, [selectedRunId, arm, status, instanceId, resolvedFilter])

  if (!selectedRunId) {
    return <p className="muted">Select a run id to view its runs.</p>
  }

  return (
    <div>
      <h1 className="page-title">Runs — {selectedRunId}</h1>
      <p className="page-subtitle">
        Individual task executions loaded from{' '}
        <code>runs/{selectedRunId}/&lt;arm&gt;/&lt;instance_id&gt;/repeat_N/run_record.json</code>.
      </p>

      <div className="filters-bar">
        <select value={arm} onChange={(e) => setArm(e.target.value)}>
          <option value="">All arms</option>
          <option value="mas_centralize">mas_centralize</option>
          <option value="mas_decentralized">mas_decentralized</option>
          <option value="mini_swe_agent">mini_swe_agent</option>
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          <option value="pending">pending</option>
          <option value="success">success</option>
          <option value="failed">failed</option>
          <option value="skipped">skipped</option>
        </select>
        <select value={resolvedFilter} onChange={(e) => setResolvedFilter(e.target.value)}>
          <option value="">Resolved: any</option>
          <option value="true">Resolved: yes</option>
          <option value="false">Resolved: no</option>
        </select>
        <input
          placeholder="Filter by instance id…"
          value={instanceId}
          onChange={(e) => setInstanceId(e.target.value)}
        />
      </div>

      {loading && <p className="muted">Loading runs…</p>}
      {error && <p className="error-text">{error}</p>}

      {!loading && !error && (
        <div className="panel">
          <table>
            <thead>
              <tr>
                <th>Instance</th>
                <th>Arm</th>
                <th>Repeat</th>
                <th>Status</th>
                <th>Grade</th>
                <th>Duration (s)</th>
                <th>Tokens</th>
                <th>Tool Calls</th>
                <th>Tool Failures</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr
                  key={run.key}
                  className="clickable-row"
                  onClick={() => navigate(`/runs/${run.arm}/${run.instance_id}/${run.repeat_index}`)}
                >
                  <td>{run.instance_id}</td>
                  <td>{run.arm}</td>
                  <td>{run.repeat_index}</td>
                  <td>
                    <StatusPill value={run.status} />
                  </td>
                  <td>
                    <ResolvedPill resolved={run.resolved} />
                  </td>
                  <td>{run.duration_seconds.toFixed(1)}</td>
                  <td>{run.total_tokens.toLocaleString()}</td>
                  <td>{run.tool_calls}</td>
                  <td>{run.tool_failures}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {runs.length === 0 && <p className="muted">No runs match the current filters.</p>}
        </div>
      )}
    </div>
  )
}
