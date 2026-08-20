import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { RuntimeHistoryRun, RuntimeName } from '../types'

function dateTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function tokens(value: number): string {
  return new Intl.NumberFormat(undefined, { notation: value >= 10_000 ? 'compact' : 'standard' }).format(value)
}

function duration(seconds: number | undefined): string {
  if (seconds === undefined) return '—'
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`
  return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
}

interface RunHistoryListProps {
  runtime: RuntimeName
  selectedRunId: string | null
  jobIsActive: boolean
  onSelected: (run: RuntimeHistoryRun) => Promise<void>
  onNewRun: () => Promise<void>
  onDeleted: () => Promise<void>
}

export default function RunHistoryList({
  runtime,
  selectedRunId,
  jobIsActive,
  onSelected,
  onNewRun,
  onDeleted,
}: RunHistoryListProps) {
  const [runs, setRuns] = useState<RuntimeHistoryRun[]>([])
  const [loading, setLoading] = useState(true)
  const [selecting, setSelecting] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [preparing, setPreparing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestId = useRef(0)

  const refresh = useCallback(async () => {
    const currentRequest = ++requestId.current
    try {
      const response = await api.getRuntimeHistory(runtime)
      if (currentRequest !== requestId.current) return
      setRuns(response.runs)
      setError(null)
    } catch (err) {
      if (currentRequest === requestId.current) setError(String(err))
    } finally {
      if (currentRequest === requestId.current) setLoading(false)
    }
  }, [runtime])

  useEffect(() => {
    setLoading(true)
    setRuns([])
    void refresh()
    const interval = window.setInterval(() => void refresh(), 3_000)
    return () => {
      window.clearInterval(interval)
      requestId.current += 1
    }
  }, [refresh])

  const select = async (run: RuntimeHistoryRun) => {
    if (jobIsActive || selecting || deleting || preparing || run.id === selectedRunId) return
    setSelecting(run.id)
    setError(null)
    try {
      const selected = await api.selectRuntimeHistory(runtime, run.id)
      await onSelected(selected)
      await refresh()
    } catch (err) {
      setError(String(err))
    } finally {
      setSelecting(null)
    }
  }

  const prepareNewRun = async () => {
    if (jobIsActive || selecting || deleting || preparing || selectedRunId === null) return
    setPreparing(true)
    setError(null)
    try {
      await api.prepareNewRuntimeRun(runtime)
      await onNewRun()
      await refresh()
    } catch (err) {
      setError(String(err))
    } finally {
      setPreparing(false)
    }
  }

  const remove = async (run: RuntimeHistoryRun) => {
    if (jobIsActive || selecting || deleting || preparing) return
    const confirmed = window.confirm(
      `Permanently delete this saved run?\n\n${run.prompt}\n\nIts copied files, session log, Engineer trajectories, usage, and metadata will be removed. This cannot be undone.`,
    )
    if (!confirmed) return
    setDeleting(run.id)
    setError(null)
    try {
      await api.deleteRuntimeHistory(runtime, run.id)
      await onDeleted()
      await refresh()
    } catch (err) {
      setError(String(err))
    } finally {
      setDeleting(null)
    }
  }

  const operationActive = selecting !== null || deleting !== null || preparing

  return (
    <div className="run-history">
      <div className="run-history-actions">
        <button
          className="new-run-button"
          type="button"
          onClick={() => void prepareNewRun()}
          disabled={jobIsActive || operationActive || selectedRunId === null}
        >
          {preparing ? 'Preparing…' : selectedRunId === null ? 'New run ready' : '+ New run'}
        </button>
        <span>{selectedRunId === null ? 'Next request starts fresh' : 'Clear continuation parent'}</span>
      </div>
      {jobIsActive && <p className="run-history-note">History changes are locked while this runtime is active.</p>}
      {error && <p className="resource-error">{error}</p>}
      {loading && runs.length === 0 && <p className="muted">Loading runs…</p>}
      {!loading && runs.length === 0 && (
        <div className="monitor-empty">
          <strong>No saved runs yet</strong>
          <span>Your first request will create an isolated snapshot.</span>
        </div>
      )}
      <div className="run-history-list" aria-live="polite">
        {runs.map((run) => {
          const selected = run.id === selectedRunId
          const isDeleting = deleting === run.id
          return (
            <div className="run-history-row" key={run.id}>
              <button
                className={`run-history-card${selected ? ' selected' : ''}`}
                type="button"
                onClick={() => void select(run)}
                disabled={jobIsActive || operationActive || selected}
                aria-current={selected ? 'true' : undefined}
                title={run.prompt}
              >
                <span className="run-history-header">
                  <span className={`run-status run-status-${run.status}`}>{run.status}</span>
                  <time dateTime={run.created_at}>{dateTime(run.created_at)}</time>
                </span>
                <strong>{run.prompt}</strong>
                <span className="run-history-stats">
                  <span>{tokens(run.usage?.total_tokens ?? 0)} tokens</span>
                  <span>{duration(run.usage?.elapsed_seconds)}</span>
                  <span>{run.changes?.file_count ?? 0} files</span>
                </span>
                <span className="run-history-footer">
                  <code>{run.id.slice(0, 20)}</code>
                  {run.parent_run_id && <span title={`Continued from ${run.parent_run_id}`}>↳ continued</span>}
                  {selected && <span>selected</span>}
                </span>
              </button>
              <button
                className="run-history-delete"
                type="button"
                onClick={() => void remove(run)}
                disabled={jobIsActive || operationActive}
                aria-label={`Delete run: ${run.prompt}`}
                title="Permanently delete this run"
              >
                {isDeleting ? (
                  '…'
                ) : (
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M4 7h16M9 7V4h6v3m-8 0 1 13h8l1-13M10 11v5m4-5v5" />
                  </svg>
                )}
              </button>
            </div>
          )
        })}
      </div>
    </div>
  )
}
