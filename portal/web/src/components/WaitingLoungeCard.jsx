import React, { useEffect, useState } from "react";

const SIGIL_NODES = [
  { id: 0, label: "Δ" },
  { id: 1, label: "Σ" },
  { id: 2, label: "Ω" },
  { id: 3, label: "λ" },
];

/**
 * Interactive Waiting Lounge rendered inside a queued assistant bubble ONLY while waiting
 * for a GPU slot on RTX 5070 Ti (`position > 0`). Dissolves once Symon begins streaming.
 */
export default function WaitingLoungeCard({ queue }) {
  const [targetNode, setTargetNode] = useState(() => Math.floor(Math.random() * SIGIL_NODES.length));
  const [streak, setStreak] = useState(0);
  const [bestStreak, setBestStreak] = useState(0);
  const [tipOffset, setTipOffset] = useState(0);

  useEffect(() => {
    const id = setInterval(() => {
      setTargetNode((prev) => (prev + 1 + Math.floor(Math.random() * 3)) % SIGIL_NODES.length);
    }, 1800);
    return () => clearInterval(id);
  }, []);

  if (!queue || Number(queue.position || 0) <= 0) return null;

  function handleTapNode(idx) {
    if (idx === targetNode) {
      const next = streak + 1;
      setStreak(next);
      if (next > bestStreak) setBestStreak(next);
      setTargetNode((idx + 1 + Math.floor(Math.random() * 3)) % SIGIL_NODES.length);
    } else {
      setStreak(0);
    }
  }

  return (
    <div className="lounge-card" role="status" aria-live="polite">
      <div className="lounge-head">
        <div className="lounge-title-row">
          <span className="thinking-spinner" aria-hidden="true" />
          <strong>
            Waiting Lounge · Queue #{queue.position}
          </strong>
        </div>
        <span className="badge up">
          {queue.active}/{queue.max_concurrent} GPU active · ~{queue.est_wait_sec}s
        </span>
      </div>

      <div className="lounge-progress" aria-hidden="true">
        <div className="lounge-progress-bar" />
      </div>

      <div className="lounge-tip" onClick={() => setTipOffset((v) => v + 1)}>
        <span className="kicker" style={{ marginRight: 6 }}>Symon 27B Tip #{(tipOffset % 5) + 1}</span>
        <span>{queue.tip}</span>
      </div>

      <div className="lounge-game">
        <div className="lounge-game-meta">
          <span style={{ fontSize: 12, fontWeight: 600, color: "#cbd5e1" }}>
            Sigil Reflex Mini-Game · Tap the glowing node
          </span>
          <span className="mono" style={{ fontSize: 11.5, color: "#6ee7b7" }}>
            Streak {streak} · Best {bestStreak}
          </span>
        </div>
        <div className="lounge-nodes" role="group" aria-label="Sigil reflex mini-game">
          {SIGIL_NODES.map((n, idx) => (
            <button
              key={n.id}
              type="button"
              className={`lounge-node ${targetNode === idx ? "target" : ""}`}
              onClick={() => handleTapNode(idx)}
            >
              {n.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
