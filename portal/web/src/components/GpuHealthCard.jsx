import React, { useEffect, useState } from "react";

const ENDPOINT = "/api/public/gpu-status";
const POLL_MS = 3000;

function toneFor(value, warnAt, hotAt) {
  if (value == null) return "var(--fg-tertiary)";
  if (value >= hotAt) return "var(--red)";
  if (value >= warnAt) return "var(--amber)";
  return "var(--accent)";
}

function Meter({ label, value, max, unit, warnAt, hotAt, detail, toneValue }) {
  const pct = value != null && max ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  const tone = toneFor(toneValue !== undefined ? toneValue : pct, warnAt, hotAt);
  return (
    <div className="gpu-meter">
      <div className="gpu-meter-head">
        <span>{label}</span>
        <span className="mono" style={{ color: tone }}>
          {value == null ? "—" : `${value}${unit}`}
          {detail ? <span className="gpu-meter-detail"> {detail}</span> : null}
        </span>
      </div>
      <div className="gpu-meter-track" aria-hidden="true">
        <div className="gpu-meter-fill" style={{ width: `${pct}%`, background: tone }} />
      </div>
    </div>
  );
}

/** Live readout of the physical GPU serving Symon (polled only while the tab is visible). */
export default function GpuHealthCard() {
  const [gpu, setGpu] = useState(null);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer = null;

    async function poll() {
      if (document.visibilityState === "visible") {
        try {
          const res = await fetch(ENDPOINT, { credentials: "same-origin", cache: "no-store" });
          const data = await res.json();
          if (alive) {
            setGpu(data && data.ok ? data : null);
            setFailed(!(data && data.ok));
          }
        } catch {
          if (alive) setFailed(true);
        }
      }
      if (alive) timer = window.setTimeout(poll, POLL_MS);
    }

    poll();
    const onVisible = () => {
      if (document.visibilityState === "visible" && alive) {
        window.clearTimeout(timer);
        poll();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  if (failed && !gpu) {
    return (
      <div className="gpu-card" data-gpu-state="offline">
        <div className="gpu-card-head">
          <span className="gpu-dot" style={{ background: "var(--fg-tertiary)" }} />
          <span className="gpu-card-title">GPU telemetry offline</span>
        </div>
      </div>
    );
  }
  if (!gpu) {
    return (
      <div className="gpu-card" data-gpu-state="loading">
        <div className="gpu-card-head">
          <span className="gpu-dot" style={{ background: "var(--fg-tertiary)" }} />
          <span className="gpu-card-title">Reading GPU…</span>
        </div>
      </div>
    );
  }

  const vramUsedGiB = gpu.vram_used_mib != null ? (gpu.vram_used_mib / 1024).toFixed(1) : null;
  const vramTotalGiB = gpu.vram_total_mib != null ? (gpu.vram_total_mib / 1024).toFixed(1) : null;
  // Under 1 GiB in use means the model is not on the GPU: it loads with the first message.
  const standby = gpu.vram_used_mib != null && gpu.vram_used_mib < 1024;
  const summary = standby
    ? `Loads on first message · ${gpu.temp_c != null ? `${gpu.temp_c}°C` : "—"}`
    : `${vramUsedGiB ?? "—"} / ${vramTotalGiB ?? "—"} GiB · ${gpu.util_pct ?? "—"}% · ${gpu.temp_c ?? "—"}°C`;
  const power = gpu.power_w != null ? Math.round(gpu.power_w) : null;
  const powerLimit = gpu.power_limit_w != null ? Math.round(gpu.power_limit_w) : null;

  return (
    <button
      type="button"
      className="gpu-card"
      data-gpu-state={standby ? "standby" : "live"}
      aria-expanded={String(expanded)}
      title={
        standby
          ? "Symon is on standby: the model loads onto this GPU with the first message. Click for details."
          : "Live telemetry from the physical GPU running Symon. Click for details."
      }
      onClick={() => setExpanded((v) => !v)}
    >
      <div className="gpu-card-head">
        <span className={`gpu-dot ${standby ? "gpu-dot-standby" : "gpu-dot-live"}`} />
        <span className="gpu-card-title">{gpu.name}</span>
        <span className={`gpu-card-live mono ${standby ? "is-standby" : ""}`}>{standby ? "STANDBY" : "LIVE"}</span>
      </div>
      <div className="gpu-card-summary mono">{summary}</div>
      {standby && !expanded ? (
        <div className="gpu-card-note">Symon loads on the first message.</div>
      ) : (
      <>
      <Meter
        label="VRAM"
        value={vramUsedGiB != null ? Number(vramUsedGiB) : null}
        max={vramTotalGiB != null ? Number(vramTotalGiB) : null}
        unit=""
        detail={vramTotalGiB ? `/ ${vramTotalGiB} GiB` : ""}
        warnAt={98}
        hotAt={99.5}
      />
      <Meter label="Load" value={gpu.util_pct} max={100} unit="%" warnAt={101} hotAt={101} />
      <Meter label="Temp" value={gpu.temp_c} max={90} unit="°C" warnAt={75} hotAt={84} toneValue={gpu.temp_c} />
      </>
      )}
      {expanded && (
        <dl className="gpu-card-details mono">
          <div>
            <dt>Power</dt>
            <dd>{power != null ? `${power} W${powerLimit ? ` / ${powerLimit} W` : ""}` : "—"}</dd>
          </div>
          <div>
            <dt>Core clock</dt>
            <dd>{gpu.sm_clock_mhz != null ? `${gpu.sm_clock_mhz} MHz` : "—"}</dd>
          </div>
          <div>
            <dt>Memory clock</dt>
            <dd>{gpu.mem_clock_mhz != null ? `${gpu.mem_clock_mhz} MHz` : "—"}</dd>
          </div>
          <div>
            <dt>Fan</dt>
            <dd>{gpu.fan_pct != null ? `${gpu.fan_pct}%` : "—"}</dd>
          </div>
          <div>
            <dt>PCIe link</dt>
            <dd>{gpu.pcie_gen != null ? `Gen ${gpu.pcie_gen} ×${gpu.pcie_width ?? "?"}` : "—"}</dd>
          </div>
          <div>
            <dt>Driver</dt>
            <dd>{gpu.driver || "—"}</dd>
          </div>
        </dl>
      )}
    </button>
  );
}
