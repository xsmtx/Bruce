import { useEffect } from 'react'
import { usePlugins } from '../hooks/usePlugins'

interface PluginsPanelProps {
  active: boolean
}

export function PluginsPanel({ active }: PluginsPanelProps) {
  const { plugins, loading, error, refresh } = usePlugins()

  useEffect(() => {
    if (active) refresh()
  }, [active, refresh])

  return (
    <div className="panel-section">
      <div className="panel-section-header">
        <span>Plugins ({plugins.length})</span>
        <button type="button" className="panel-refresh" onClick={refresh} disabled={loading}>
          Refresh
        </button>
      </div>
      {error && <div className="panel-error">Error: {error}</div>}
      <ul className="plugin-list">
        {plugins.map((plugin) => (
          <li key={plugin.key} className="plugin-item">
            <div className="plugin-name">{plugin.name}</div>
            <div className="plugin-description">{plugin.description}</div>
          </li>
        ))}
      </ul>
    </div>
  )
}
