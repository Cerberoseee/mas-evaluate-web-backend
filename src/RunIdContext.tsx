import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api } from './api'

interface RunIdContextValue {
  runIds: string[]
  selectedRunId: string | null
  setSelectedRunId: (runId: string) => void
  loading: boolean
  error: string | null
  refresh: () => void
}

const RunIdContext = createContext<RunIdContextValue | null>(null)

export function RunIdProvider({ children }: { children: ReactNode }) {
  const [runIds, setRunIds] = useState<string[]>([])
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api
      .listRunIds()
      .then((ids) => {
        if (cancelled) return
        setRunIds(ids)
        setError(null)
        setSelectedRunId((current) => current ?? ids[0] ?? null)
      })
      .catch((err) => {
        if (!cancelled) setError(String(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [reloadToken])

  const refresh = () => setReloadToken((token) => token + 1)

  return (
    <RunIdContext.Provider value={{ runIds, selectedRunId, setSelectedRunId, loading, error, refresh }}>
      {children}
    </RunIdContext.Provider>
  )
}

export function useRunIds() {
  const ctx = useContext(RunIdContext)
  if (!ctx) throw new Error('useRunIds must be used within RunIdProvider')
  return ctx
}
