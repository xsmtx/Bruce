import { MemoryPanel } from './MemoryPanel'
import { PluginsPanel } from './PluginsPanel'
import { SystemPanel } from './SystemPanel'
import { AgentRunsPanel } from './AgentRunsPanel'

interface SidePanelProps {
  open: boolean
  onClose: () => void
}

export function SidePanel({ open, onClose }: SidePanelProps) {
  return (
    <div className={`side-panel${open ? ' open' : ''}`}>
      <div className="side-panel-header">
        <span>System</span>
        <button type="button" className="side-panel-close" onClick={onClose} aria-label="Close panel">
          ×
        </button>
      </div>
      <div className="side-panel-body">
        <SystemPanel active={open} />
        <AgentRunsPanel active={open} />
        <MemoryPanel active={open} />
        <PluginsPanel active={open} />
      </div>
    </div>
  )
}
