export function StatusPill({ value }: { value: string }) {
  const normalized = value.toLowerCase()
  const className = ['pending', 'skipped'].includes(normalized)
    ? 'pill-pending'
    : normalized === 'success'
      ? 'pill-success'
      : normalized === 'failed'
        ? 'pill-failed'
        : 'pill-pending'
  return <span className={`pill ${className}`}>{value}</span>
}

export function ResolvedPill({ resolved }: { resolved: boolean | null }) {
  if (resolved === null) return <span className="pill pill-pending">not graded</span>
  return resolved ? (
    <span className="pill pill-success">resolved</span>
  ) : (
    <span className="pill pill-failed">unresolved</span>
  )
}
