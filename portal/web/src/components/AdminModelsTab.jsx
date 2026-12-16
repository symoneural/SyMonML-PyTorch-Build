import React from "react";
import { handleLinkClick } from "../nav/destinations.js";

export default function AdminModelsTab({
  adminModels,
  modelLineupFilter,
  setModelLineupFilter,
  modelToggleBusy,
  onConfirmToggle,
}) {
  return (
    <section id="admin-models" aria-label="Model Commissioning Activation" data-admin-models="1">
      <div className="compact-card" style={{ marginBottom: 12 }}>
        <div className="ts-card-head">
          <div>
            <div className="kicker">Commissioning Control · Persistent Activation</div>
            <h2 style={{ margin: "4px 0 6px", fontSize: 18 }}>Model Enable / Disable Registry</h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "var(--fg-secondary)" }}>
              Activate each Symon model here once you finish setting up, training, and verifying it using{" "}
              <span className="mono">docs/&lt;model&gt;.md</span> and <span className="mono">scripts/&lt;model&gt;/</span>.
              Every change is saved server-side with an audit trail.
            </p>
          </div>
        </div>
      </div>

      {adminModels.error && <div className="notice err" style={{ marginBottom: 12 }}>{adminModels.error}</div>}
      {!adminModels.loaded && <div className="compact-card">Loading models…</div>}

      {adminModels.loaded && (
        <>
          <div className="filter-strip" style={{ marginBottom: 12 }} role="group" aria-label="Filter models by lineup">
            {[
              { id: "all", label: `All (${adminModels.models.length})` },
              { id: "llm", label: `LLM (${adminModels.models.filter((x) => (x.lineup || "llm") === "llm").length})` },
              { id: "imager", label: `Imager (${adminModels.models.filter((x) => x.lineup === "imager").length})` },
              { id: "vision", label: `Vision (${adminModels.models.filter((x) => x.lineup === "vision").length})` },
              { id: "enabled", label: `Enabled (${adminModels.models.filter((x) => x.enabled).length})` },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                className={`btn btn-sm ${modelLineupFilter === f.id ? "btn-primary" : ""}`}
                onClick={() => setModelLineupFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>
          <div className="admin-list" style={{ marginBottom: 16 }}>
            {adminModels.models
              .filter((m) =>
                modelLineupFilter === "all"
                  ? true
                  : modelLineupFilter === "enabled"
                  ? Boolean(m.enabled)
                  : (m.lineup || "llm") === modelLineupFilter,
              )
              .map((m) => (
                <div className="admin-row" key={m.id} data-admin-model-id={m.id} data-model-enabled={m.enabled ? "1" : "0"}>
                  <div className="admin-row-main">
                    <div className="admin-row-title">
                      {m.name}{" "}
                      <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)" }}>
                        ({m.id})
                      </span>
                    </div>
                    <div className="admin-row-meta">
                      <span className={`badge ${m.enabled ? "up" : ""}`}>
                        {m.enabled ? "ENABLED · ACTIVE" : "DISABLED"}
                      </span>
                      {m.is_training && <span className="badge up">TRAINING LIVE</span>}
                      <span className="badge">engine: {m.engine}</span>
                      {m.io_signature && <span className="badge">{m.io_signature}</span>}
                      {m.build_wave && <span className="badge">{m.build_wave}</span>}
                      {m.checkpoint_count > 0 && <span className="badge">{m.checkpoint_count} ckpts</span>}
                      {m.export_count > 0 && <span className="badge up">{m.export_count} safetensors</span>}
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--fg-tertiary)", marginTop: 4 }}>
                      {m.doc_path ? `Guide: ${m.doc_path} · ` : ""}Scripts: {m.scripts_dir}/ ({(m.scripts || []).length})
                    </div>
                  </div>
                  <div className="admin-row-actions">
                    <a
                      href={`/portal/models/${m.id}/`}
                      className="btn btn-sm"
                      onClick={(e) => handleLinkClick(e, `/portal/models/${m.id}/`, true)}
                    >
                      Monitor →
                    </a>
                    <button
                      type="button"
                      className={`btn btn-sm ${m.enabled ? "" : "btn-primary"}`}
                      disabled={modelToggleBusy || m.enabled}
                      onClick={() => onConfirmToggle({ model: m, targetEnabled: true })}
                      data-model-action="enable"
                    >
                      Enable
                    </button>
                    <button
                      type="button"
                      className={`btn btn-sm ${!m.enabled ? "" : "btn-danger"}`}
                      disabled={modelToggleBusy || !m.enabled}
                      onClick={() => onConfirmToggle({ model: m, targetEnabled: false })}
                      data-model-action="disable"
                    >
                      Disable
                    </button>
                  </div>
                </div>
              ))}
          </div>
        </>
      )}

      <div className="compact-card">
        <div className="kicker">Model Activation Audit History</div>
        <div className="admin-list" style={{ gap: 6, marginTop: 8 }}>
          {adminModels.audit.length === 0 ? (
            <div className="notice" style={{ marginTop: 0 }}>No activation changes logged yet.</div>
          ) : (
            adminModels.audit.map((row) => (
              <div className="admin-row" key={row.id} style={{ padding: "8px 10px" }}>
                <div className="admin-row-main">
                  <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>
                    {row.model_id}: {row.old_enabled === null ? "(unset)" : row.old_enabled ? "enabled" : "disabled"} → {row.new_enabled ? "enabled" : "disabled"}
                  </div>
                  <div className="admin-row-meta">
                    <span className="mono" style={{ fontSize: 11, color: "var(--fg-secondary)" }}>{row.changed_utc}</span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--fg-secondary)" }}>by {row.changed_by_email || "admin"}</span>
                    {row.note && <span className="badge">{row.note}</span>}
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}
