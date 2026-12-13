import RavenCalcWidget from "../components/RavenCalcWidget.jsx";

/**
 * Frontend First-Party Application Integration Registry.
 * New native SyMoNeuRaL apps integrated into SymonChat register here cleanly
 * without adding chat modes, topbar tabs, or duplicate rendering logic.
 */
export const FIRST_PARTY_APP_CARDS = {
  ravencalc: {
    id: "ravencalc",
    name: "RavenCalc",
    tagline: "Exact math, calculus & interactive graphs",
    standaloneHref: "/ravencalc/",
    Component: RavenCalcWidget,
  },
};

export function getFirstPartyAppSpec(appId) {
  return FIRST_PARTY_APP_CARDS[String(appId || "").toLowerCase()] || null;
}
