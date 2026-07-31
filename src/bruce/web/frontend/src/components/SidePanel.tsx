import { MemoryPanel } from './MemoryPanel'
import { PluginsPanel } from './PluginsPanel'
import { SystemPanel } from './SystemPanel'
import { AgentRunsPanel } from './AgentRunsPanel'
import { MicLevelPanel } from './MicLevelPanel'
import { SkillsPanel } from './SkillsPanel'

interface SidePanelProps {
  open: boolean
  onClose: () => void
  voiceEnabled: boolean
  micLevel: number
}

export function SidePanel({ open, onClose, voiceEnabled, micLevel }: SidePanelProps) {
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
        <MicLevelPanel enabled={voiceEnabled} level={micLevel} />
        <AgentRunsPanel active={open} />
        <SkillsPanel active={open} />
        <MemoryPanel active={open} />
        <PluginsPanel active={open} />
      </div>
    </div>
  )
}
