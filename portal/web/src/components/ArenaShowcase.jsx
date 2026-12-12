import React from "react";
import { ARENA_COMMISSIONING } from "../data/arenaResults.js";

/**
 * Minimal 4-stat hardware & capability strip.
 */
export default function ArenaShowcase() {
  const { winner } = ARENA_COMMISSIONING;

  return (
    <section id="arena-showcase" className="arena-section" aria-label="Symon 27B Metrics">
      <div className="arena-metrics">
        <div className="metric-box">
          <span>Parameters</span>
          <strong>{winner.params || "27B"}</strong>
        </div>
        <div className="metric-box">
          <span>Context</span>
          <strong>{winner.contextWindow}</strong>
        </div>
        <div className="metric-box">
          <span>Speed</span>
          <strong>{winner.genTokPerSec} tok/s</strong>
        </div>
        <div className="metric-box">
          <span>Coding</span>
          <strong>{winner.arenaPassed} / {winner.arenaTotal}</strong>
        </div>
      </div>
    </section>
  );
}
