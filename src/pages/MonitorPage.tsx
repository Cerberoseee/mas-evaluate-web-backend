import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import ChangesDrawer from '../components/ChangesDrawer'
import RunHistoryList from '../components/RunHistoryList'
import RuntimeResources from '../components/RuntimeResources'
import UsagePanel from '../components/UsagePanel'
import type { MonitorState, RuntimeHistoryRun, RuntimeJob, RuntimeName } from '../types'

const RUNTIMES: { value: RuntimeName; label: string }[] = [
  { value: 'centralized', label: 'Centralized' },
  { value: 'decentralized', label: 'Decentralized' },
]

function formatTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString()
}

export default function MonitorPage() {
  const [runtime, setRuntime] = useState<RuntimeName>('centralized')
  const [snapshot, setSnapshot] = useState<MonitorState | null>(null)
  const [connection, setConnection] = useState<'connecting' | 'live' | 'reconnecting'>('connecting')
  const [error, setError] = useState<string | null>(null)
  const [prompt, setPrompt] = useState('Build a CLI Todo App with JSON storage')
  const [runtimeJob, setRuntimeJob] = useState<RuntimeJob | null>(null)
  const [launching, setLaunching] = useState(false)
  const [launchError, setLaunchError] = useState<string | null>(null)
  const [changesOpen, setChangesOpen] = useState(false)
  const [leftTab, setLeftTab] = useState<'agents' | 'runs'>('agents')
  const chatRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    let disposed = false
    setSnapshot(null)
    setRuntimeJob(null)
    setError(null)
    setLaunchError(null)
    setChangesOpen(false)
    setConnection('connecting')

    api
      .getMonitor(runtime)
      .then((state) => {
        if (!disposed) {
          setSnapshot(state)
          setRuntimeJob(state.runtime_job)
        }
      })
      .catch((err) => {
        if (!disposed) setError(String(err))
      })

    const source = new EventSource(api.streamMonitorUrl(runtime))
    source.onopen = () => {
      if (!disposed) {
        setConnection('live')
        setError(null)
      }
    }
    source.addEventListener('snapshot', (event) => {
      if (disposed) return
      try {
        const state = JSON.parse((event as MessageEvent<string>).data) as MonitorState
        setSnapshot(state)
        setRuntimeJob(state.runtime_job)
        setConnection('live')
        setError(null)
      } catch {
        setError('The monitor received an invalid update.')
      }
    })
    source.onerror = () => {
      if (!disposed) setConnection('reconnecting')
    }

    return () => {
      disposed = true
      source.close()
    }
  }, [runtime])

  useEffect(() => {
    const chat = chatRef.current
    if (chat) chat.scrollTop = chat.scrollHeight
  }, [runtime, snapshot?.messages.length])

  const jobIsActive = runtimeJob?.status === 'pending' || runtimeJob?.status === 'running'

  const handleLaunch = async () => {
    const submittedPrompt = prompt.trim()
    if (!submittedPrompt || launching || jobIsActive) return
    setLaunching(true)
    setLaunchError(null)
    try {
      const job = await api.startRuntime(runtime, submittedPrompt)
      setRuntimeJob(job)
      setPrompt('')
    } catch (err) {
      setLaunchError(String(err))
    } finally {
      setLaunching(false)
    }
  }

  const handleStop = async () => {
    if (!runtimeJob || !jobIsActive) return
    setLaunchError(null)
    try {
      await api.cancelRuntimeJob(runtime, runtimeJob.id)
      setRuntimeJob((job) => (job ? { ...job, status: 'cancelled' } : job))
    } catch (err) {
      setLaunchError(String(err))
    }
  }

  const handleHistorySelected = async (_run: RuntimeHistoryRun) => {
    const state = await api.getMonitor(runtime)
    setSnapshot(state)
    setRuntimeJob(state.runtime_job)
    setChangesOpen(false)
  }

  const handleNewRun = async () => {
    const state = await api.getMonitor(runtime)
    setSnapshot(state)
    setRuntimeJob(state.runtime_job)
    setChangesOpen(false)
  }

  const closeChanges = useCallback(() => setChangesOpen(false), [])
  const status = snapshot?.status ?? 'idle'

  return (
    <div className="monitor-page">
      <div className="monitor-toolbar">
        <div>
          <h1 className="page-title">Live Agent Monitor</h1>
          <p className="page-subtitle">
            Send a prompt to the selected MAS runtime and watch its agents, messages, and working data live.
          </p>
        </div>
        <div className="monitor-controls">
          <label htmlFor="runtime-select">Runtime</label>
          <select
            id="runtime-select"
            value={runtime}
            onChange={(event) => setRuntime(event.target.value as RuntimeName)}
          >
            {RUNTIMES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <button
            className="changes-icon-button"
            type="button"
            onClick={() => setChangesOpen(true)}
            aria-label="Show file changes"
            title="Show file changes"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="6" cy="5" r="2" />
              <circle cx="6" cy="19" r="2" />
              <circle cx="18" cy="12" r="2" />
              <path d="M6 7v10M8 5h3a7 7 0 0 1 7 5" />
            </svg>
          </button>
          <span className={`connection-state ${connection}`}>
            <span className="connection-dot" /> {connection}
          </span>
          <span className={`monitor-status status-${status}`}>{status}</span>
        </div>
      </div>

      {error && <p className="monitor-error">{error}</p>}

      <UsagePanel usage={snapshot?.usage} />

      <div className="monitor-grid">
        <section className="panel monitor-agents" aria-labelledby="left-panel-title">
          <div className="monitor-panel-heading">
            <div>
              <h2 id="left-panel-title">{leftTab === 'agents' ? 'Agents' : 'Runs'}</h2>
              <span>
                {leftTab === 'agents'
                  ? snapshot?.active_agent
                    ? `${snapshot.active_agent} is in turn`
                    : 'No active turn'
                  : snapshot?.history_run_id
                    ? 'Select a saved snapshot'
                    : 'No saved snapshot selected'}
              </span>
            </div>
          </div>
          <div className="left-panel-tabs" role="tablist" aria-label="Monitor sidebar">
            <button
              id="agents-tab"
              type="button"
              role="tab"
              aria-selected={leftTab === 'agents'}
              className={leftTab === 'agents' ? 'active' : ''}
              onClick={() => setLeftTab('agents')}
            >
              Agents
            </button>
            <button
              id="runs-tab"
              type="button"
              role="tab"
              aria-selected={leftTab === 'runs'}
              className={leftTab === 'runs' ? 'active' : ''}
              onClick={() => setLeftTab('runs')}
            >
              Runs
            </button>
          </div>
          <div
            className="left-panel-content"
            role="tabpanel"
            aria-labelledby={leftTab === 'agents' ? 'agents-tab' : 'runs-tab'}
          >
            {leftTab === 'agents' ? (
            <>
              <div className="agent-list">
                {(snapshot?.agents ?? []).map((agent) => (
                  <article className={`agent-card${agent.active ? ' active' : ''}`} key={agent.name}>
                    <span
                      className={`agent-indicator${agent.active ? ' active' : ''}`}
                      aria-label={agent.active ? 'Currently active' : 'Inactive'}
                    />
                    <div>
                      <strong>{agent.name}</strong>
                      <p>{agent.role}</p>
                      {agent.active && <small>Working now…</small>}
                    </div>
                  </article>
                ))}
              </div>
              {!snapshot && <p className="muted">Loading agents…</p>}
            </>
          ) : (
            <RunHistoryList
              runtime={runtime}
              selectedRunId={snapshot?.history_run_id ?? null}
              jobIsActive={jobIsActive}
              onSelected={handleHistorySelected}
              onNewRun={handleNewRun}
              onDeleted={handleNewRun}
            />
            )}
          </div>
        </section>

        <section className="panel monitor-chat" aria-labelledby="messages-title">
          <div className="monitor-panel-heading">
            <div>
              <h2 id="messages-title">Agent messages</h2>
              <span>{snapshot?.session ?? 'Waiting for a session log'}</span>
            </div>
            <span className="message-count">{snapshot?.messages.length ?? 0}</span>
          </div>
          <div className="chat-feed" ref={chatRef} aria-live="polite">
            {(snapshot?.messages ?? []).map((message) => (
              <article className={`chat-message source-${message.source.toLowerCase()}`} key={message.id}>
                <header>
                  <strong>{message.source}</strong>
                  <span className={`message-type type-${message.type}`}>{message.type.replace('_', ' ')}</span>
                  <time dateTime={message.timestamp}>{formatTime(message.timestamp)}</time>
                </header>
                <p>{message.content}</p>
              </article>
            ))}
            {snapshot && snapshot.messages.length === 0 && (
              <div className="monitor-empty">
                <strong>No messages yet</strong>
                <span>Start either MAS runtime and its latest session will appear here.</span>
              </div>
            )}
            {!snapshot && <div className="monitor-empty">Connecting to the monitor…</div>}
          </div>

          <div className="runtime-composer">
            {runtimeJob && (
              <div className={`runtime-job-state job-${runtimeJob.status}`}>
                <span>{runtimeJob.status}</span>
                <code title={runtimeJob.display_command}>{runtimeJob.display_command}</code>
              </div>
            )}
            {launchError && <p className="composer-error">{launchError}</p>}
            <div className="composer-input-row">
              <textarea
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault()
                    void handleLaunch()
                  }
                }}
                placeholder="Build a CLI Todo App with JSON storage"
                aria-label="Prompt for the selected MAS runtime"
                rows={2}
                disabled={launching || jobIsActive}
              />
              {jobIsActive ? (
                <button className="composer-stop" type="button" onClick={() => void handleStop()}>
                  Stop
                </button>
              ) : (
                <button
                  className="composer-send"
                  type="button"
                  onClick={() => void handleLaunch()}
                  disabled={launching || !prompt.trim()}
                >
                  {launching ? 'Starting…' : 'Run'}
                </button>
              )}
            </div>
            <small>
              Enter to run · Shift+Enter for a new line. This starts the selected LLM workflow and may incur API costs.
              {snapshot?.history_run_id
                ? ` The new run will continue from ${snapshot.history_run_id.slice(0, 20)}.`
                : ' The first run will copy the runtime’s current data.'}
            </small>
          </div>
        </section>

        <RuntimeResources runtime={runtime} snapshot={snapshot} />
      </div>
      <ChangesDrawer runtime={runtime} open={changesOpen} onClose={closeChanges} />
    </div>
  )
}
