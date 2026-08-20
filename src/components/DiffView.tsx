export function DiffView({ diff }: { diff: string }) {
  const lines = diff.split('\n')
  return (
    <pre className="diff-view">
      {lines.map((line, index) => {
        let className = ''
        if (line.startsWith('+') && !line.startsWith('+++')) className = 'diff-line-add'
        else if (line.startsWith('-') && !line.startsWith('---')) className = 'diff-line-del'
        else if (line.startsWith('diff ') || line.startsWith('index ') || line.startsWith('@@')) {
          className = 'diff-line-meta'
        }
        return (
          <div key={index} className={className}>
            {line}
          </div>
        )
      })}
    </pre>
  )
}
