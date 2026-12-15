import React, { useState } from "react";
import { reqJson } from "../utils/api.js";

export default function MiningControlSection({ miningOverview, onRefresh, onNotice }) {
  const [host, setHost] = useState("");
  const [label, setLabel] = useState("");
  const [protocol, setProtocol] = useState("auto");
  const [tariff, setTariff] = useState("0.045");
  const [busy, setBusy] = useState(false);

  const fleet = miningOverview?.fleet || {};
  const miners = fleet.miners || [];
  const benchmarks = miningOverview?.profitability_benchmarks || [];
  const feePolicy = miningOverview?.devfee_policy || {};
  const builds = miningOverview?.firmware_builds || {};
  const scheduler = miningOverview?.scheduler || {};
  const netBase = miningOverview?.network_baseline || {};

  const handleAddMiner = async (e) => {
    e.preventDefault();
    if (!host.trim()) return;
    setBusy(true);
    try {
      const res = await reqJson("/api/admin/mining/fleet", {
        method: "POST",
        body: JSON.stringify({
          host: host.trim(),
          label: label.trim() || host.trim(),
          protocol,
        }),
      });
      setHost("");
      setLabel("");
      onNotice?.({
        text: `Probed ${res.miner?.label || host}: ${res.miner?.reachable ? "ONLINE" : "OFFLINE"}`,
        kind: res.miner?.reachable ? "up" : "warn",
      });
      await onRefresh?.(Number(tariff) || 0.045);
    } catch (err) {
      onNotice?.({ text: err.message || "Failed to add/probe miner.", kind: "err" });
    } finally {
      setBusy(false);
    }
  };

  const handleReprobe = async (id) => {
    setBusy(true);
    try {
      await reqJson(`/api/admin/mining/fleet/${encodeURIComponent(id)}/probe`, { method: "POST" });
      await onRefresh?.(Number(tariff) || 0.045);
    } catch (err) {
      onNotice?.({ text: err.message || "Probe failed.", kind: "err" });
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (id) => {
    setBusy(true);
    try {
      await reqJson(`/api/admin/mining/fleet/${encodeURIComponent(id)}`, { method: "DELETE" });
      await onRefresh?.(Number(tariff) || 0.045);
    } catch (err) {
      onNotice?.({ text: err.message || "Remove failed.", kind: "err" });
    } finally {
      setBusy(false);
    }
  };

  const handleTariffReload = async () => {
    const val = Number(tariff);
    if (Number.isNaN(val) || val < 0 || val > 1) return;
    await onRefresh?.(val);
  };

  return (
    <div className="compact-card" data-mining-control="1">
      <div className="ts-card-head">
        <div>
          <div className="kicker">Symon Mining Control &amp; ASIC R&amp;D</div>
          <h3 style={{ margin: 0 }}>
            Fleet ({fleet.reachable_count ?? 0}/{fleet.count ?? 0} Online) · {fleet.total_hashrate_ths ?? 0} TH/s · {fleet.total_power_w ?? 0} W
          </h3>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <span className={`badge ${feePolicy.commercial_fee_activated ? "warn" : "up"}`}>
            {feePolicy.commercial_fee_activated ? "DEVFEE ACTIVE" : "DEVFEE LOCKED (0 bps)"}
          </span>
          <span className={`badge ${scheduler?.control?.state === "running" ? "up" : ""}`}>
            R&amp;D Loop: {scheduler?.control?.state || "uninitialized"}
          </span>
        </div>
      </div>

      <div className="admin-row-meta" style={{ marginTop: 8 }}>
        <span className="badge mono">BTC: ${Number(netBase.btc_usd || 0).toLocaleString()}</span>
        <span className="badge mono">Diff: {netBase.network_difficulty_t ?? "?"}T</span>
        <span className="badge mono">Hashprice: ${netBase.sha256_hashprice_usd_per_th_day ?? "?"}/TH/d</span>
        <span className="badge">{miningOverview?.hardware_registry_count ?? 0} Hardware Models</span>
        <span className="badge">{(builds.artifacts || []).length} Verified Build Artifacts</span>
      </div>

      <form
        onSubmit={handleAddMiner}
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
          gap: 8,
          marginTop: 12,
          padding: 10,
          borderRadius: 10,
          background: "rgba(255,255,255,0.03)",
          border: "1px solid var(--hairline)",
        }}
      >
        <input
          type="text"
          className="select-field"
          placeholder="Label (e.g. Lab S19j #1)"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
        <input
          type="text"
          className="select-field mono"
          placeholder="LAN IP (e.g. 192.168.1.50)"
          value={host}
          onChange={(e) => setHost(e.target.value)}
        />
        <select className="select-field" value={protocol} onChange={(e) => setProtocol(e.target.value)}>
          <option value="auto">Auto (Vendor APIs)</option>
          <option value="cgminer_tcp">CGMiner TCP :4028</option>
          <option value="whatsminer_tcp">Whatsminer TCP :4433</option>
          <option value="braiins_rest">Braiins OS+ REST</option>
          <option value="bitaxe_axeos">Bitaxe AxeOS HTTP</option>
        </select>
        <button type="submit" className="btn btn-sm" disabled={busy || !host.trim()}>
          {busy ? "Probing..." : "Probe & Register LAN Miner"}
        </button>
      </form>

      {miners.length > 0 && (
        <div className="admin-list" style={{ marginTop: 10 }}>
          {miners.map((m) => (
            <div key={m.id} className="admin-row" style={{ padding: "8px 10px" }}>
              <div className="admin-row-main">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div className="admin-row-title">
                    {m.label} <span className="mono" style={{ fontSize: 11.5 }}>({m.host}:{m.port} · {m.protocol})</span>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleReprobe(m.id)}>Probe</button>
                    <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleRemove(m.id)}>Remove</button>
                  </div>
                </div>
                <div className="admin-row-meta">
                  <span className={`badge ${m.reachable ? "up" : "warn"}`}>{m.reachable ? "ONLINE" : "UNREACHABLE"}</span>
                  <span className="badge">{m.model}</span>
                  <span className="badge mono">{m.hashrate_ths} TH/s · {m.power_w} W · {m.efficiency_j_per_th} J/TH</span>
                  <span className="badge">{m.temp_max_c}°C</span>
                  <span className="badge mono">{m.firmware_version}</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <div style={{ marginTop: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
          <div className="kicker">Profitability &amp; Break-Even Benchmarks</div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <label htmlFor="mining-tariff" style={{ fontSize: 12, color: "var(--fg-secondary)" }}>Electricity $/kWh</label>
            <input
              id="mining-tariff"
              type="number"
              step="0.005"
              min="0"
              max="1"
              className="select-field mono"
              style={{ width: 88, minHeight: 34, padding: "4px 8px" }}
              value={tariff}
              onChange={(e) => setTariff(e.target.value)}
            />
            <button type="button" className="btn btn-sm" onClick={handleTariffReload}>Recalc</button>
          </div>
        </div>
        <div className="admin-list">
          {benchmarks.map((row) => (
            <div key={row.id} className="admin-row" style={{ padding: "7px 10px" }}>
              <div className="admin-row-main">
                <div className="admin-row-title">{row.label}</div>
                <div className="admin-row-meta">
                  <span className="badge mono">{row.hashrate_ths} TH/s @ {row.power_w} W ({row.efficiency_j_per_th} J/TH)</span>
                  <span className={`badge ${row.profitable ? "up" : "warn"}`}>
                    Net: ${row.net_profit_usd_day}/day
                  </span>
                  <span className="badge">Break-even: ${row.break_even_usd_per_kwh}/kWh</span>
                  <span className="badge">DevFee: {row.devfee_bps} bps</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {(builds.artifacts || []).length > 0 && (
        <div style={{ marginTop: 12 }}>
          <div className="kicker" style={{ marginBottom: 6 }}>Staged Firmware &amp; Emulation Artifacts (No Physical Auto-Flash)</div>
          <div className="admin-row-meta">
            {(builds.artifacts || []).map((a) => (
              <span key={a.name} className={`badge mono ${a.validation_stage === "emulator_verified" ? "up" : ""}`}>
                {a.name} ({a.validation_stage})
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
