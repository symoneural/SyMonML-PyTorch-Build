import React from "react";
import { IconDatabase } from "./Icons.jsx";
import { CATEGORY_LABELS, formatDateShort, formatHumanBytes } from "../utils/formatters.js";

export default function AdminMinioTab({
  minioData,
  minioQuery,
  setMinioQuery,
  minioCategory,
  setMinioCategory,
  groupedMinio,
}) {
  const summary = minioData.storage_summary || null;
  const disk = summary?.physical_disk || null;
  const stranded = summary?.stranded_precutover_store || null;
  const unsynced = summary?.unsynced_local_weights || null;
  const backups = summary?.backups || null;
  const symoncloud = summary?.symoncloud || null;

  return (
    <section id="minio-browser" aria-label="MinIO Read-Only Checkpoint Browser">
      <div className="compact-card" style={{ marginBottom: 12 }}>
        <div className="kicker" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <IconDatabase width={14} height={14} />
          <span>Read-Only Checkpoint Browser · Same-Origin</span>
        </div>
        <h2 style={{ margin: "4px 0 4px", fontSize: 18 }}>
          Bucket <span className="mono">{minioData.bucket}</span>
        </h2>
        <div className="admin-row-meta">
          <span className={`badge ${minioData.ok ? "up" : ""}`}>
            {!minioData.loaded ? "loading" : minioData.ok ? "online" : "unavailable"}
          </span>
          <span className="badge">read-only</span>
          <span className="mono" style={{ fontSize: 12, color: "var(--fg-secondary)" }}>
            Live bucket: {minioData.count} objects · {minioData.total_gib} GiB · {minioData.tracks.length} tracks
          </span>
        </div>

        {summary && (
          <div
            className="admin-row-meta"
            data-minio-storage-tiers="1"
            style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid var(--border-subtle)" }}
          >
            {disk?.free_gb != null && (
              <span className="badge">
                /MinIO Disk: {disk.free_gb} / {disk.total_gb} GiB free ({disk.pct_used}% used)
              </span>
            )}
            {stranded?.exists && (
              <span className="badge" title="Pre-cutover store awaiting verified SHA-256 recovery">
                Pre-Cutover Backup: {stranded.xl_meta_objects} objects · {stranded.total_gib} GiB ({stranded.status})
              </span>
            )}
            {unsynced && (
              <span className="badge">
                Unsynced Training Weights: {unsynced.not_in_live_minio_count ?? 0} / {unsynced.total_count ?? 0} ({unsynced.not_in_live_minio_gib ?? 0} GiB)
              </span>
            )}
            {backups && (
              <span className="badge">
                SQLite WAL Backups: {backups.snapshot_count ?? 0} snapshots
              </span>
            )}
            {symoncloud && (
              <span className="badge">
                SymonCloud 30 TB: {symoncloud.catalog_count ?? 0} artifacts
              </span>
            )}
          </div>
        )}

        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ position: "relative" }}>
            <input
              id="minio-search"
              type="search"
              className="select-field"
              value={minioQuery}
              onChange={(e) => setMinioQuery(e.target.value)}
              placeholder="Filter checkpoints by track, run, or filename..."
              aria-label="Filter MinIO checkpoints"
            />
          </div>
          <div className="filter-strip" role="group" aria-label="Filter by artifact type">
            {Object.entries(CATEGORY_LABELS).map(([catKey, catLabel]) => (
              <button
                key={catKey}
                type="button"
                className={`btn btn-sm ${minioCategory === catKey ? "btn-primary" : ""}`}
                onClick={() => setMinioCategory(catKey)}
              >
                {catLabel}
              </button>
            ))}
          </div>
        </div>
      </div>

      {minioData.error && (
        <div className="notice err" style={{ marginTop: 0, marginBottom: 12 }} role="alert">
          {minioData.error}
        </div>
      )}

      {minioData.loaded && !minioData.error && groupedMinio.length === 0 && (
        <div className="notice" style={{ marginTop: 0 }}>
          No checkpoints match the current filter.
        </div>
      )}

      <div className="admin-list">
        {groupedMinio.map(([trackName, trackItems]) => {
          const trackBytes = trackItems.reduce((acc, it) => acc + Number(it.size_bytes || 0), 0);
          return (
            <div key={trackName} className="compact-card" style={{ padding: "12px 14px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                <strong style={{ fontSize: 13.5 }}>{trackName}</strong>
                <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                  {trackItems.length} item{trackItems.length === 1 ? "" : "s"} · {formatHumanBytes(trackBytes)}
                </span>
              </div>
              <div className="admin-list" style={{ gap: 6 }}>
                {trackItems.map((it) => (
                  <div className="admin-row" key={it.key} style={{ padding: "9px 11px" }}>
                    <div className="admin-row-main">
                      <div className="admin-row-title mono" style={{ fontSize: 12.5 }}>
                        {it.filename}
                      </div>
                      <div className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)", overflowWrap: "anywhere" }}>
                        {it.key}
                      </div>
                      <div className="admin-row-meta">
                        <span className="badge">{CATEGORY_LABELS[it.category] || it.category}</span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--fg-secondary)" }}>
                          {formatHumanBytes(it.size_bytes)}
                        </span>
                        {it.last_modified && (
                          <span className="mono" style={{ fontSize: 11, color: "var(--fg-tertiary)" }}>
                            {formatDateShort(it.last_modified)}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
