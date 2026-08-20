import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { RuntimeChanges, RuntimeName } from '../types'
import { DiffView } from './DiffView'

interface ChangesDrawerProps {
  runtime: RuntimeName
  open: boolean
  onClose: () => void
}

export default function ChangesDrawer({ runtime, open, onClose }: ChangesDrawerProps) {
  const [changes, setChanges] = useState<RuntimeChanges | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestId = useRef(0)
  const drawerRef = useRef<HTMLElement | null>(null)
  const closeButtonRef = useRef<HTMLButtonElement | null>(null)

  const loadChanges = useCallback(async () => {
    const currentRequest = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const result = await api.getMonitorChanges(runtime)
      if (currentRequest === requestId.current) setChanges(result)
    } catch (err) {
      if (currentRequest === requestId.current) setError(String(err))
    } finally {
      if (currentRequest === requestId.current) setLoading(false)
    }
  }, [runtime])

  useEffect(() => {
    if (!open) return
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setChanges(null)
    void loadChanges()
    const focusFrame = window.requestAnimationFrame(() => {
      closeButtonRef.current?.focus()
    })
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
        return
      }
      if (event.key !== 'Tab' || !drawerRef.current) return
      const focusable = Array.from(
        drawerRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => element.offsetParent !== null)
      if (focusable.length === 0) {
        event.preventDefault()
        drawerRef.current.focus()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      requestId.current += 1
      window.cancelAnimationFrame(focusFrame)
      window.removeEventListener('keydown', handleKeyDown)
      previousFocus?.focus()
    }
  }, [loadChanges, onClose, open])

  if (!open) return null

  return (
    <div
      className="changes-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <aside
        ref={drawerRef}
        className="changes-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="changes-title"
        tabIndex={-1}
      >
        <header className="changes-header">
          <div>
            <span className="changes-eyebrow">Pull request preview</span>
            <h2 id="changes-title">Files changed</h2>
          </div>
          <div className="changes-header-actions">
            <button type="button" onClick={() => void loadChanges()} disabled={loading}>
              Refresh
            </button>
            <button
              ref={closeButtonRef}
              className="changes-close"
              type="button"
              onClick={onClose}
              aria-label="Close file changes"
            >
              ×
            </button>
          </div>
        </header>

        {loading && !changes && <div className="changes-empty">Reading workspace changes…</div>}
        {error && <p className="changes-error">{error}</p>}

        {changes && !changes.available && (
          <div className="changes-empty">
            <strong>Changes unavailable</strong>
            <span>{changes.message}</span>
          </div>
        )}

        {changes?.available && (
          <>
            <div className="changes-summary">
              <div>
                <strong>{changes.file_count}</strong>
                <span>files</span>
              </div>
              <div className="changes-additions">+{changes.additions}</div>
              <div className="changes-deletions">−{changes.deletions}</div>
              <span className="changes-source">
                {changes.source === 'working_tree' ? 'Working tree' : 'Latest commit'}
              </span>
            </div>

            {changes.commit && (
              <div className="changes-commit">
                <code>{changes.commit.sha.slice(0, 7)}</code>
                <span title={changes.commit.subject}>{changes.commit.subject}</span>
                <small>{changes.commit.author}</small>
              </div>
            )}

            <div className="changes-body">
              <div className="changed-files" aria-label="Changed files">
                {changes.files.map((file) => (
                  <div className="changed-file" key={`${file.status}:${file.path}`}>
                    <span className={`change-status status-${file.status}`}>{file.status[0].toUpperCase()}</span>
                    <span className="changed-file-path" title={file.previous_path ? `${file.previous_path} → ${file.path}` : file.path}>
                      {file.previous_path ? `${file.previous_path} → ${file.path}` : file.path}
                    </span>
                    <span className="changed-file-stats">
                      <b>+{file.additions}</b> <i>−{file.deletions}</i>
                    </span>
                  </div>
                ))}
                {changes.files.length === 0 && <div className="changes-empty">No changed files.</div>}
              </div>

              <div className="changes-diff">
                {changes.diff ? <DiffView diff={changes.diff} /> : <div className="changes-empty">No textual diff.</div>}
              </div>
            </div>
            {changes.truncated && (
              <p className="changes-warning">Large changes were truncated to keep the preview responsive.</p>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
