import { useSystemStatus } from '../hooks/useSystemStatus'

interface SystemPanelProps {
  active: boolean
}

function MeterBar({ label, percent }: { label: string; percent: number }) {
  return (
    <div className="meter">
      <div className="meter-label">
        <span>{label}</span>
        <span>{percent.toFixed(0)}%</span>
      </div>
      <div className="meter-track">
        <div className="meter-fill" style={{ width: `${Math.min(100, Math.max(0, percent))}%` }} />
      </div>
    </div>
  )
}

export function SystemPanel({ active }: SystemPanelProps) {
  const status = useSystemStatus(active)

  return (
    <div className="panel-section">
      <div className="panel-section-header">
        <span>Resources</span>
      </div>
      {!status.available && <div className="panel-empty">System monitoring plugin not loaded.</div>}
      {status.available && (
        <div className="system-meters">
          {status.cpu_percent !== null && <MeterBar label="CPU" percent={status.cpu_percent} />}
          {status.mem_percent !== null && (
            <MeterBar
              label={`RAM (${status.mem_used_gb?.toFixed(1)} / ${status.mem_total_gb?.toFixed(1)} GB)`}
              percent={status.mem_percent}
            />
          )}
          {status.gpu_name ? (
            <>
              {status.gpu_util_percent !== null && <MeterBar label="GPU" percent={status.gpu_util_percent} />}
              <div className="gpu-details">
                {status.gpu_name} · {status.gpu_mem_used_mb?.toFixed(0)}/{status.gpu_mem_total_mb?.toFixed(0)} MB ·{' '}
                {status.gpu_temp_c?.toFixed(0)}°C
              </div>
            </>
          ) : (
            <div className="panel-empty">No GPU detected.</div>
          )}
        </div>
      )}
    </div>
  )
}
