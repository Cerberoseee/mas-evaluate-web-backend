import { useEffect, useState } from 'react'
import { api } from '../api'
import type { ManifestDetail, ManifestSummary } from '../types'

export default function ManifestsPage() {
  const [manifests, setManifests] = useState<ManifestSummary[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<ManifestDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .listManifests()
      .then((items) => {
        setManifests(items)
        setSelected((current) => current ?? items[0]?.name ?? null)
      })
      .catch((err) => setError(String(err)))
  }, [])

  useEffect(() => {
    if (!selected) return
    setLoading(true)
    api
      .getManifest(selected)
      .then(setDetail)
      .catch((err) => setError(String(err)))
      .finally(() => setLoading(false))
  }, [selected])

  return (
    <div>
      <h1 className="page-title">Manifests</h1>
      <p className="page-subtitle">
        Frozen task subsets produced by <code>mas-evaluate prepare-suite</code>, read from{' '}
        <code>manifests/*.json</code>.
      </p>

      {error && <p className="error-text">{error}</p>}

      <div className="panel">
        <h2>Available manifests</h2>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Dataset</th>
              <th>Split</th>
              <th>Strategy</th>
              <th>Tasks</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {manifests.map((m) => (
              <tr key={m.name} className="clickable-row" onClick={() => setSelected(m.name)}>
                <td>{m.name === selected ? <strong>{m.name}</strong> : m.name}</td>
                <td>{m.dataset_name}</td>
                <td>{m.dataset_split}</td>
                <td>{m.selection_strategy}</td>
                <td>{m.task_count}</td>
                <td>{new Date(m.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {loading && <p className="muted">Loading manifest…</p>}

      {detail && !loading && (
        <div className="panel">
          <h2>
            {selected} — {detail.tasks.length} tasks
          </h2>
          <table>
            <thead>
              <tr>
                <th>Instance ID</th>
                <th>Repo</th>
                <th>Version</th>
                <th>FAIL_TO_PASS</th>
                <th>PASS_TO_PASS</th>
              </tr>
            </thead>
            <tbody>
              {detail.tasks.map((task) => (
                <tr key={task.instance_id}>
                  <td>{task.instance_id}</td>
                  <td>{task.repo}</td>
                  <td>{task.version ?? '—'}</td>
                  <td>{task.fail_to_pass.length}</td>
                  <td>{task.pass_to_pass.length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
