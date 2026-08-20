import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type {
  DataFileContent,
  EngineerLogDetail,
  MonitorState,
  RuntimeName,
} from '../types'

interface RuntimeResourcesProps {
  runtime: RuntimeName
  snapshot: MonitorState | null
}

function formatTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString()
}

function formatSize(value: number | null): string {
  if (value === null) return ''
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}

export default function RuntimeResources({ runtime, snapshot }: RuntimeResourcesProps) {
  const [tab, setTab] = useState<'files' | 'engineer'>('files')
  const [selectedFile, setSelectedFile] = useState<DataFileContent | null>(null)
  const [selectedLog, setSelectedLog] = useState<EngineerLogDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestId = useRef(0)

  useEffect(() => {
    requestId.current += 1
    setSelectedFile(null)
    setSelectedLog(null)
    setLoading(false)
    setError(null)
  }, [runtime])

  const openFile = async (path: string) => {
    const currentRequest = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const file = await api.getMonitorFile(runtime, path)
      if (currentRequest === requestId.current) setSelectedFile(file)
    } catch (err) {
      if (currentRequest === requestId.current) setError(String(err))
    } finally {
      if (currentRequest === requestId.current) setLoading(false)
    }
  }

  const openEngineerLog = async (name: string) => {
    const currentRequest = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const log = await api.getEngineerLog(runtime, name)
      if (currentRequest === requestId.current) setSelectedLog(log)
    } catch (err) {
      if (currentRequest === requestId.current) setError(String(err))
    } finally {
      if (currentRequest === requestId.current) setLoading(false)
    }
  }

  const switchTab = (nextTab: 'files' | 'engineer') => {
    requestId.current += 1
    setLoading(false)
    setTab(nextTab)
    setError(null)
  }

  return (
    <section className="panel monitor-data" aria-labelledby="resources-title">
      <div className="monitor-panel-heading">
        <div>
          <h2 id="resources-title">Runtime resources</h2>
          <span>
            {tab === 'files'
              ? `${snapshot?.data_entries.length ?? 0} working-data entries`
              : `${snapshot?.engineer_logs.length ?? 0} Engineer turns`}
          </span>
        </div>
      </div>

      <div className="resource-tabs" role="tablist" aria-label="Runtime resources">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'files'}
          className={tab === 'files' ? 'active' : ''}
          onClick={() => switchTab('files')}
        >
          Working data
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'engineer'}
          className={tab === 'engineer' ? 'active' : ''}
          onClick={() => switchTab('engineer')}
        >
          Engineer logs
        </button>
      </div>

      {error && <p className="resource-error">{error}</p>}
      {loading && <div className="resource-loading">Loading…</div>}

      {tab === 'files' && !selectedFile && (
        <>
          <code className="data-root" title={snapshot?.data_root}>
            {snapshot?.data_root ?? 'data/'}
          </code>
          <div className="data-tree" aria-busy={loading}>
            {(snapshot?.data_entries ?? []).map((entry) => {
              const depth = entry.path.split('/').length - 1
              const style = { paddingLeft: `${0.55 + depth * 0.8}rem` }
              const title = `${entry.path}${entry.modified_at ? `\nModified ${formatTime(entry.modified_at)}` : ''}`
              if (entry.kind === 'directory') {
                return (
                  <div className="data-entry directory" key={`directory:${entry.path}`} style={style} title={title}>
                    <span className="data-icon" aria-hidden="true">▾</span>
                    <span className="data-name">{entry.name}</span>
                  </div>
                )
              }
              return (
                <button
                  type="button"
                  className="data-entry file"
                  key={`file:${entry.path}`}
                  style={style}
                  title={`${title}\nClick to preview`}
                  onClick={() => void openFile(entry.path)}
                >
                  <span className="data-icon" aria-hidden="true">·</span>
                  <span className="data-name">{entry.name}</span>
                  <span className="data-size">{formatSize(entry.size)}</span>
                </button>
              )
            })}
            {snapshot && snapshot.data_entries.length === 0 && (
              <div className="monitor-empty">The runtime data directory is empty.</div>
            )}
          </div>
          <div className="data-updated">Last runtime update: {formatTime(snapshot?.updated_at ?? null)}</div>
        </>
      )}

      {tab === 'files' && selectedFile && (
        <div className="resource-detail">
          <div className="resource-detail-toolbar">
            <button type="button" onClick={() => setSelectedFile(null)}>← Files</button>
            <button type="button" aria-label="Reload file preview" onClick={() => void openFile(selectedFile.path)}>Reload</button>
          </div>
          <h3 title={selectedFile.path}>{selectedFile.path}</h3>
          <div className="resource-meta">
            <span>{formatSize(selectedFile.size)}</span>
            <span>{selectedFile.mime_type}</span>
            <span>{formatTime(selectedFile.modified_at)}</span>
          </div>
          {selectedFile.binary ? (
            <div className="monitor-empty">Binary files cannot be previewed.</div>
          ) : (
            <pre className="resource-content">{selectedFile.content || '(empty file)'}</pre>
          )}
          {selectedFile.truncated && (
            <p className="resource-warning">Preview truncated to the first 512 KB.</p>
          )}
        </div>
      )}

      {tab === 'engineer' && !selectedLog && (
        <div className="engineer-log-list" aria-busy={loading}>
          {(snapshot?.engineer_logs ?? []).map((log) => (
            <button type="button" key={log.name} onClick={() => void openEngineerLog(log.name)}>
              <span>
                <strong>Engineer turn {log.turn}</strong>
                <small>{formatTime(log.modified_at)}</small>
              </span>
              <span className="log-size">{formatSize(log.size)}</span>
            </button>
          ))}
          {snapshot && snapshot.engineer_logs.length === 0 && (
            <div className="monitor-empty">No Engineer trajectory logs found.</div>
          )}
        </div>
      )}

      {tab === 'engineer' && selectedLog && (
        <div className="resource-detail engineer-detail">
          <div className="resource-detail-toolbar">
            <button type="button" onClick={() => setSelectedLog(null)}>← Engineer logs</button>
            <button type="button" aria-label="Reload Engineer log" onClick={() => void openEngineerLog(selectedLog.name)}>Reload</button>
          </div>
          <h3>Engineer turn {selectedLog.turn}</h3>
          <div className="engineer-summary">
            <span>Status <strong>{selectedLog.exit_status}</strong></span>
            <span>API calls <strong>{selectedLog.api_calls ?? '—'}</strong></span>
            <span>Cost <strong>{selectedLog.cost == null ? '—' : `$${selectedLog.cost.toFixed(4)}`}</strong></span>
          </div>
          <div className="trajectory-entries">
            {selectedLog.entries.map((entry, index) => (
              <article className={`trajectory-entry role-${entry.role}`} key={`${entry.role}:${index}`}>
                <header>{entry.role}</header>
                {entry.content && <pre>{entry.content}</pre>}
                {entry.tool_calls.map((tool, toolIndex) => (
                  <div className="trajectory-tool" key={`${tool.name}:${toolIndex}`}>
                    <strong>{tool.name}</strong>
                    <pre>{tool.arguments}</pre>
                  </div>
                ))}
              </article>
            ))}
            {selectedLog.entries.length === 0 && (
              <div className="monitor-empty">This trajectory has no execution entries.</div>
            )}
          </div>
          {selectedLog.truncated && (
            <p className="resource-warning">Long trajectory content was truncated for display.</p>
          )}
        </div>
      )}
    </section>
  )
}
