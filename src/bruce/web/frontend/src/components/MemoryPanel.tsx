import { useEffect, useState } from 'react'
import { useMemoryFacts } from '../hooks/useMemoryFacts'

function DeleteButton({ onDelete }: { onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false)

  useEffect(() => {
    if (!confirming) return
    const timer = setTimeout(() => setConfirming(false), 3000)
    return () => clearTimeout(timer)
  }, [confirming])

  if (confirming) {
    return (
      <button
        type="button"
        className="fact-delete confirm"
        onClick={() => {
          setConfirming(false)
          onDelete()
        }}
      >
        Confirm?
      </button>
    )
  }
  return (
    <button type="button" className="fact-delete" onClick={() => setConfirming(true)}>
      Delete
    </button>
  )
}

interface MemoryPanelProps {
  active: boolean
}

export function MemoryPanel({ active }: MemoryPanelProps) {
  const { facts, loading, error, refresh, deleteFact } = useMemoryFacts()

  useEffect(() => {
    if (active) refresh()
  }, [active, refresh])

  return (
    <div className="panel-section">
      <div className="panel-section-header">
        <span>Memory ({facts.length})</span>
        <button type="button" className="panel-refresh" onClick={refresh} disabled={loading}>
          Refresh
        </button>
      </div>
      {error && <div className="panel-error">Error: {error}</div>}
      {!error && !loading && facts.length === 0 && <div className="panel-empty">No facts remembered yet.</div>}
      <ul className="fact-list">
        {facts.map((fact) => (
          <li key={fact.id} className="fact-item">
            <div className="fact-category">{fact.category}</div>
            <div className="fact-content">{fact.content}</div>
            <DeleteButton onDelete={() => deleteFact(fact.id)} />
          </li>
        ))}
      </ul>
    </div>
  )
}
