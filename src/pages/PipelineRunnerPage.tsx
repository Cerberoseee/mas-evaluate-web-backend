import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { PipelineJob } from '../types'

const SUBCOMMANDS = [
  {
    id: 'prepare-suite',
    label: 'prepare-suite',
    description: 'Build a frozen task manifest from a dataset (or local JSONL) sample.',
    fields: [
      { name: 'manifest-path', label: 'Manifest path', placeholder: 'manifests/demo.json' },
      { name: 'dataset-jsonl', label: 'Dataset JSONL (optional)', placeholder: 'path/to/tasks.jsonl' },
      { name: 'count', label: 'Task count', placeholder: '5' },
    ],
  },
  {
    id: 'run-benchmark',
    label: 'run-benchmark',
    description: 'Execute the configured arms against every task in the manifest.',
    fields: [
      { name: 'config', label: 'Study config path', placeholder: 'study.example.toml' },
      { name: 'manifest-path', label: 'Manifest path', placeholder: 'manifests/demo.json' },
    ],
  },
  {
    id: 'grade-runs',
    label: 'grade-runs',
    description: 'Grade completed runs with the official SWE-bench harness.',
    fields: [
      { name: 'config', label: 'Study config path', placeholder: 'study.example.toml' },
      { name: 'manifest-path', label: 'Manifest path', placeholder: 'manifests/demo.json' },
      { name: 'run-id', label: 'Run id', placeholder: 'demo' },
    ],
  },
  {
    id: 'report',
    label: 'report',
    description: 'Aggregate graded runs into summary/CSV/Markdown reports.',
    fields: [
      { name: 'config', label: 'Study config path', placeholder: 'study.example.toml' },
      { name: 'run-id', label: 'Run id', placeholder: 'demo' },
    ],
  },
] as const

export default function PipelineRunnerPage() {
  const [subcommand, setSubcommand] = useState<(typeof SUBCOMMANDS)[number]['id']>('prepare-suite')
  const [values, setValues] = useState<Record<string, string>>({})
  const [activeJob, setActiveJob] = useState<PipelineJob | null>(null)
  const [logLines, setLogLines] = useState<string[]>([])
  const [jobs, setJobs] = useState<PipelineJob[]>([])
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const eventSourceRef = useRef<EventSource | null>(null)

  const spec = SUBCOMMANDS.find((s) => s.id === subcommand)!

  const refreshJobs = () => {
    api.listPipelineJobs().then(setJobs).catch(() => undefined)
  }

  useEffect(() => {
    refreshJobs()
  }, [])

  useEffect(() => {
    return () => {
      eventSourceRef.current?.close()
    }
  }, [])

  const handleStart = async () => {
    setStarting(true)
    setError(null)
    setLogLines([])
    try {
      const args = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim() !== ''))
      const job = await api.runPipelineCommand(subcommand, args)
      setActiveJob(job)
      attachStream(job.id)
      refreshJobs()
    } catch (err) {
      setError(String(err))
    } finally {
      setStarting(false)
    }
  }

  const attachStream = (jobId: string) => {
    eventSourceRef.current?.close()
    const source = new EventSource(api.streamPipelineJobUrl(jobId))
    source.onmessage = (event) => {
      try {
        setLogLines((lines) => [...lines, JSON.parse(`"${event.data.replaceAll('"', '\\"')}"`)])
      } catch {
        setLogLines((lines) => [...lines, event.data])
      }
    }
    source.addEventListener('end', () => {
      source.close()
      api.getPipelineJob(jobId).then((job) => setActiveJob(job))
      refreshJobs()
    })
    source.onerror = () => {
      source.close()
    }
    eventSourceRef.current = source
  }

  const handleViewJob = async (job: PipelineJob) => {
    const detail = await api.getPipelineJob(job.id)
    setActiveJob(detail)
    setLogLines(detail.lines)
    if (detail.status === 'running' || detail.status === 'pending') {
      attachStream(job.id)
    } else {
      eventSourceRef.current?.close()
    }
  }

  return (
    <div>
      <h1 className="page-title">Pipeline Runner</h1>
      <p className="page-subtitle">
        Invokes <code>uv run mas-evaluate &lt;subcommand&gt;</code> as a subprocess inside the{' '}
        <code>mas-evaluate-script</code> checkout and streams its combined stdout/stderr live. No pipeline
        logic is reimplemented here.
      </p>

      <div className="grid-1">
        <div className="panel">
          <h2>New command</h2>
          <div className="form-row">
            <label>Subcommand</label>
            <select
              value={subcommand}
              onChange={(e) => {
                setSubcommand(e.target.value as typeof subcommand)
                setValues({})
              }}
            >
              {SUBCOMMANDS.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <p className="muted" style={{ marginTop: '-0.4rem' }}>
            {spec.description}
          </p>

          {spec.fields.map((field) => (
            <div className="form-row" key={field.name}>
              <label>{field.label}</label>
              <input
                placeholder={field.placeholder}
                value={values[field.name] ?? ''}
                onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
              />
            </div>
          ))}

          {error && <p className="error-text">{error}</p>}

          <button className="button" onClick={handleStart} disabled={starting}>
            {starting ? 'Starting…' : `Run ${spec.label}`}
          </button>

          <p className="muted" style={{ marginTop: '0.75rem', fontSize: '0.75rem' }}>
            Note: <code>run-benchmark</code> and <code>grade-runs</code> can take a long time and require the
            configured MAS adapters (and Docker, for grading) to be available on this machine.
          </p>
        </div>

        <div className="panel">
          <h2>Job history</h2>
          <table>
            <thead>
              <tr>
                <th>Command</th>
                <th>Status</th>
                <th>Started</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id} className="clickable-row" onClick={() => handleViewJob(job)}>
                  <td>{job.display_command}</td>
                  <td>{job.status}</td>
                  <td>{job.started_at ? new Date(job.started_at).toLocaleTimeString() : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {jobs.length === 0 && <p className="muted">No jobs started yet.</p>}
        </div>
      </div>

      {activeJob && (
        <div className="panel">
          <h2>
            Live output — {activeJob.display_command} <span className="muted">({activeJob.status})</span>
          </h2>
          <pre className="log-viewer">{logLines.join('\n') || 'Waiting for output…'}</pre>
        </div>
      )}
    </div>
  )
}
