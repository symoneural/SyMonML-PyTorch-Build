import React, { useEffect } from "react";

/**
 * Reusable Apple-dark HistoryDialog component for token purchases and usage debits.
 */
export default function HistoryDialog({ open, onClose, ledger = [] }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <div
      id="modal-ledger"
      className={`modal-backdrop ${open ? "open" : ""}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card" role="dialog" aria-label="Token Purchase and Usage History">
        <div className="modal-head">
          <h2>Token Purchase &amp; Usage History</h2>
          <button id="btn-close-ledger" type="button" className="btn btn-sm" onClick={onClose}>
            Close
          </button>
        </div>
        <div className="table-wrap">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Type</th>
                <th>Delta</th>
                <th>Balance</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody id="sc-ledger-tbody">
              {ledger.length === 0 ? (
                <tr>
                  <td colSpan={5} style={{ color: "var(--fg-tertiary)" }}>
                    No purchases or usage recorded yet.
                  </td>
                </tr>
              ) : (
                ledger.map((row, idx) => (
                  <tr key={row.id || idx}>
                    <td className="mono">{(row.created_utc || "").slice(0, 19).replace("T", " ")}</td>
                    <td>
                      <span className={`badge ${row.delta_tokens >= 0 ? "up" : ""}`}>{row.kind}</span>
                    </td>
                    <td className="mono">
                      {row.delta_tokens >= 0
                        ? `+${Number(row.delta_tokens).toLocaleString()}`
                        : Number(row.delta_tokens).toLocaleString()}
                    </td>
                    <td className="mono">{Number(row.balance_after).toLocaleString()}</td>
                    <td style={{ color: "var(--fg-secondary)", fontSize: 12 }}>{row.note}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
