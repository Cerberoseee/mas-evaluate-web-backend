import { NavLink, Route, Routes } from 'react-router-dom'
import { RunIdProvider, useRunIds } from './RunIdContext'
import DashboardPage from './pages/DashboardPage'
import RunsPage from './pages/RunsPage'
import RunDetailPage from './pages/RunDetailPage'
import ManifestsPage from './pages/ManifestsPage'
import PipelineRunnerPage from './pages/PipelineRunnerPage'
import MonitorPage from './pages/MonitorPage'

function RunIdSelector() {
  const { runIds, selectedRunId, setSelectedRunId, loading, error } = useRunIds()

  if (loading) return <span className="run-selector muted">loading run ids…</span>
  if (error) return <span className="run-selector error">failed to load run ids</span>
  if (runIds.length === 0) return <span className="run-selector muted">no runs found</span>

  return (
    <select
      className="run-selector"
      value={selectedRunId ?? ''}
      onChange={(event) => setSelectedRunId(event.target.value)}
      aria-label="Select run id"
    >
      {runIds.map((id) => (
        <option key={id} value={id}>
          {id}
        </option>
      ))}
    </select>
  )
}

function AppShell() {
  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-title">mas-evaluate</span>
          <span className="brand-subtitle">demo console</span>
        </div>
        <nav className="app-nav">
          <NavLink to="/" end>
            Dashboard
          </NavLink>
          <NavLink to="/runs">Runs</NavLink>
          <NavLink to="/manifests">Manifests</NavLink>
          <NavLink to="/pipeline">Pipeline Runner</NavLink>
          <NavLink to="/monitor">Monitor</NavLink>
        </nav>
        <div className="header-actions">
          <RunIdSelector />
        </div>
      </header>
      <main className="app-main">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:arm/:instanceId/:repeatIndex" element={<RunDetailPage />} />
          <Route path="/manifests" element={<ManifestsPage />} />
          <Route path="/pipeline" element={<PipelineRunnerPage />} />
          <Route path="/monitor" element={<MonitorPage />} />
        </Routes>
      </main>
      <footer className="app-footer">
        Reads artifacts from and drives the CLI of{' '}
        <code>mas-evaluate-script</code> — this UI does not modify that repository.
      </footer>
    </div>
  )
}

export default function App() {
  return (
    <RunIdProvider>
      <AppShell />
    </RunIdProvider>
  )
}
