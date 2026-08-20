import { useEffect, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api } from '../api'
import { useRunIds } from '../RunIdContext'
import type { ReportSummaryResponse } from '../types'

export default function DashboardPage() {
  const { selectedRunId } = useRunIds()
  const [data, setData] = useState<ReportSummaryResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!selectedRunId) return
    setLoading(true)
    setError(null)
    api
      .getReportSummary(selectedRunId)
      .then(setData)
      .catch((err) => setError(String(err)))
      .finally(() => setLoading(false))
  }, [selectedRunId])

  if (!selectedRunId) {
    return <p className="muted">Select a run id to view its dashboard.</p>
  }

  return (
    <div>
      <h1 className="page-title">Dashboard — {selectedRunId}</h1>
      <p className="page-subtitle">
        Comparison across evaluation arms, computed from{' '}
        <code>mas-evaluate report</code> artifacts
        {data?.source === 'computed_live' ? ' (computed live from run records; no cached report found)' : ''}.
      </p>

      {loading && <p className="muted">Loading report…</p>}
      {error && <p className="error-text">{error}</p>}

      {data && (
        <>
          <div className="panel">
            <h2>Summary</h2>
            <table>
              <thead>
                <tr>
                  <th>Arm</th>
                  <th>Runs</th>
                  <th>Graded</th>
                  <th>Resolved</th>
                  <th>Resolved Rate</th>
                  <th>Avg Duration (s)</th>
                  <th>Avg Tokens</th>
                  <th>Avg Tool Calls</th>
                  <th>Avg Tool Failures</th>
                </tr>
              </thead>
              <tbody>
                {data.summary.map((row) => (
                  <tr key={row.arm}>
                    <td>{row.arm}</td>
                    <td>{row.runs}</td>
                    <td>{row.graded_runs}</td>
                    <td>{row.resolved_runs}</td>
                    <td>{(row.resolved_rate * 100).toFixed(1)}%</td>
                    <td>{row.avg_duration_seconds.toFixed(1)}</td>
                    <td>{row.avg_total_tokens.toLocaleString()}</td>
                    <td>{row.avg_tool_calls.toFixed(2)}</td>
                    <td>{row.avg_tool_failures.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid-2">
            <div className="panel">
              <h2>Resolved rate by arm</h2>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={data.summary.map((r) => ({ ...r, resolved_pct: r.resolved_rate * 100 }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a2f3a" />
                  <XAxis dataKey="arm" stroke="#8b93a1" fontSize={12} />
                  <YAxis stroke="#8b93a1" fontSize={12} unit="%" />
                  <Tooltip
                    contentStyle={{ background: '#171a21', border: '1px solid #2a2f3a' }}
                    formatter={(value) => `${Number(value).toFixed(1)}%`}
                  />
                  <Bar dataKey="resolved_pct" name="Resolved %" fill="#7fd8a0" radius={4} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="panel">
              <h2>Avg tokens &amp; duration by arm</h2>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={data.summary}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a2f3a" />
                  <XAxis dataKey="arm" stroke="#8b93a1" fontSize={12} />
                  <YAxis stroke="#8b93a1" fontSize={12} />
                  <Tooltip contentStyle={{ background: '#171a21', border: '1px solid #2a2f3a' }} />
                  <Legend />
                  <Bar dataKey="avg_duration_seconds" name="Avg Duration (s)" fill="#5b9dff" radius={4} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="panel">
            <h2>Paired deltas ({data.paired_deltas.length})</h2>
            <p className="muted" style={{ marginTop: 0 }}>
              Per-instance comparison between arms on the same task &amp; repeat index.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Instance</th>
                  <th>Repeat</th>
                  <th>Base Arm</th>
                  <th>Compare Arm</th>
                  <th>Resolved Δ</th>
                  <th>Token Δ</th>
                  <th>Latency Δ (s)</th>
                </tr>
              </thead>
              <tbody>
                {data.paired_deltas.slice(0, 50).map((delta, idx) => (
                  <tr key={idx}>
                    <td>{delta.instance_id}</td>
                    <td>{delta.repeat_index}</td>
                    <td>{delta.base_arm}</td>
                    <td>{delta.compare_arm}</td>
                    <td style={{ color: delta.resolved_delta > 0 ? '#7fd8a0' : delta.resolved_delta < 0 ? '#ff6b6b' : undefined }}>
                      {delta.resolved_delta > 0 ? '+' : ''}
                      {delta.resolved_delta}
                    </td>
                    <td>
                      {delta.token_delta > 0 ? '+' : ''}
                      {delta.token_delta.toLocaleString()}
                    </td>
                    <td>
                      {delta.latency_delta > 0 ? '+' : ''}
                      {delta.latency_delta.toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.paired_deltas.length > 50 && (
              <p className="muted">Showing first 50 of {data.paired_deltas.length} pairs.</p>
            )}
          </div>
        </>
      )}
    </div>
  )
}
