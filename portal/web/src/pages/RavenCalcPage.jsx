import React, { useEffect, useState } from "react";
import AppShell, { DrawerSessionFooter } from "../components/AppShell.jsx";
import ArtifactDrawer from "../components/ArtifactDrawer.jsx";
import CreditsDialog from "../components/CreditsDialog.jsx";
import RavenCalcWidget from "../components/RavenCalcWidget.jsx";
import SiteDrawerNav, { PublicBottomBar, PublicTopRight } from "../components/SiteDrawerNav.jsx";
import { IconBrandGlyph, IconCalculator } from "../components/Icons.jsx";
import { handleLinkClick, isAdminUser, navigateTo } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

const EXAMPLES = [
  { label: "d/dx (x^3 * sin(x))", op: "differentiate", expr: "x**3 * sin(x)", varName: "x" },
  { label: "∫ exp(-x^2) dx [−oo, oo]", op: "integrate", expr: "exp(-x**2)", varName: "x", lower: "-oo", upper: "oo" },
  { label: "Solve x^2 - 5x + 6 = 0", op: "solve", expr: "x**2 - 5*x + 6", varName: "x" },
  { label: "Limit sin(x)/x → 0", op: "limit", expr: "sin(x)/x", varName: "x", point: "0" },
  { label: "Factor x^4 - 16", op: "factor", expr: "x**4 - 16", varName: "x" },
  { label: "Graph sin(x) + 0.5*cos(2*x)", op: "plot", expr: "sin(x) + 0.5*cos(2*x)", varName: "x" },
];

export default function RavenCalcPage() {
  const [railOpen, setRailOpen] = useState(false);
  const [user, setUser] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [authLoaded, setAuthLoaded] = useState(false);
  const [wallet, setWallet] = useState({ balance_tokens: 0, unlimited: false, subscription: null });
  const [packsData, setPacksData] = useState({ packs: [], stripe: { mode: "unconfigured" } });
  const [packsOpen, setPacksOpen] = useState(false);
  const [buyingPack, setBuyingPack] = useState("");
  const [manageBusy, setManageBusy] = useState(false);
  const [packsMsg, setPacksMsg] = useState({ text: "", kind: "" });
  const [activeArtifact, setActiveArtifact] = useState(null);
  const [activeSeed, setActiveSeed] = useState({
    app_id: "ravencalc",
    kind: "interactive",
    request: { operation: "differentiate", expression: "x**3 * sin(x)", variable: "x" },
  });
  const [history, setHistory] = useState([]);

  useEffect(() => {
    let alive = true;
    async function load() {
      const auth = await reqJson("/api/auth/status").catch(() => null);
      if (!alive) return;
      if (auth) {
        setAuthRequired(Boolean(auth.auth_required));
        setUser(auth.user || null);
      }
      setAuthLoaded(true);
      if (auth?.user) {
        const [bal, pk] = await Promise.all([
          reqJson("/api/billing/balance").catch(() => null),
          reqJson("/api/billing/packs").catch(() => null),
        ]);
        if (!alive) return;
        if (bal) setWallet(bal);
        if (pk) setPacksData(pk);
      }
    }
    load();
    return () => {
      alive = false;
    };
  }, []);

  async function handleBuyPack(pack) {
    const packId = typeof pack === "string" ? pack : pack?.id || "";
    if (!packId) return;
    setBuyingPack(packId);
    setPacksMsg({ text: "", kind: "" });
    try {
      const res = await reqJson("/api/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ pack_id: packId, origin: window.location.origin }),
      });
      if (res.checkout_url) {
        window.location.assign(res.checkout_url);
      }
    } catch (err) {
      setPacksMsg({ text: err.message, kind: "err" });
    } finally {
      setBuyingPack("");
    }
  }

  async function handleManageSubscription() {
    setPacksMsg({ text: "", kind: "" });
    setManageBusy(true);
    try {
      const res = await reqJson("/api/billing/portal", { method: "POST" });
      if (res.portal_url) {
        window.location.assign(res.portal_url);
      }
    } catch (err) {
      setPacksMsg({ text: err.message, kind: "err" });
      setManageBusy(false);
    }
  }

  function recordCardHistory(cardDoc) {
    if (!cardDoc) return;
    const expr = cardDoc.input?.text || cardDoc.plot?.series?.[0]?.expression || "";
    const out = cardDoc.result?.text || (cardDoc.plot ? `Plot [${cardDoc.plot.x_min}, ${cardDoc.plot.x_max}]` : "");
    if (!expr) return;
    setHistory((prev) => [{ id: `${Date.now()}`, expr, out, card: cardDoc }, ...prev].slice(0, 10));
  }

  const showSignInGate = authLoaded && authRequired && !user;

  return (
    <div className="chat-viewport">
      <AppShell
        id="rc-standalone-shell"
        title="RavenCalc"
        subtitle=""
        drawerOpen={railOpen}
        onToggleDrawer={() => setRailOpen((v) => !v)}
        onCloseDrawer={() => setRailOpen(false)}
        sidebarHeader={
          <a className="brand" href="/" onClick={(e) => handleLinkClick(e, "/", true, () => setRailOpen(false))}>
            <span className="brand-mark">
              <IconBrandGlyph size={20} />
            </span>
            <span>SyMoNeuRaL</span>
          </a>
        }
        sidebarBody={
          <SiteDrawerNav
            user={user}
            activeId="ravencalc"
            showAdminNav={isAdminUser(user)}
            onNavigate={() => setRailOpen(false)}
          />
        }
        sidebarFooter={<DrawerSessionFooter user={user} />}
        topRight={
          user ? (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <button
                type="button"
                className="status-pill"
                onClick={() => setPacksOpen(true)}
                title="View or add tokens"
              >
                <span className={`status-dot ${wallet.unlimited || wallet.balance_tokens > 0 ? "ok" : "warn"}`} />
                <span>{wallet.unlimited ? "UNLIMITED" : `${Number(wallet.balance_tokens || 0).toLocaleString()} tok`}</span>
              </button>
              <a className="btn btn-sm" href="/apps/" onClick={(e) => handleLinkClick(e, "/apps/", true)} data-nav-id="back-to-apps">
                Symon Portal
              </a>
              <a className="btn btn-primary btn-sm" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                Back to Chat
              </a>
            </div>
          ) : (
            <PublicTopRight user={user} />
          )
        }
        bottomBar={!user ? <PublicBottomBar activeId="overview" /> : null}
      >
        <div className="chat-workspace-row">
          <div className="thread-scroll">
            <div className="rc-standalone-wrap">
              <header className="rc-standalone-hero">
                <div className="rc-standalone-title-row">
                  <span className="rc-standalone-badge">
                    <IconCalculator />
                  </span>
                  <div>
                    <h1>RavenCalc</h1>
                    <p>
                      Deterministic SymPy calculus, exact equation solving, rule-by-rule steps, and interactive coordinate graphing.
                    </p>
                  </div>
                </div>
              </header>

              {showSignInGate ? (
                <section className="auth-sheet" style={{ margin: "24px auto" }}>
                  <h1>Sign in to use RavenCalc</h1>
                  <p className="auth-sub">
                    RavenCalc shares your SyMoNeuRaL authentication and token metering controls.
                  </p>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <a
                      className="btn btn-primary"
                      href="/symonchat/?auth=signin&next=/calculate/"
                      onClick={(e) => handleLinkClick(e, "/symonchat/?auth=signin&next=/calculate/", true)}
                    >
                      Sign in / Sign up
                    </a>
                    <a className="btn" href="/" onClick={(e) => handleLinkClick(e, "/", true)}>
                      Open SymonChat
                    </a>
                  </div>
                </section>
              ) : (
                <>
                  <div className="rc-examples-strip" aria-label="Example expressions">
                    {EXAMPLES.map((ex) => (
                      <button
                        key={ex.label}
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          setActiveSeed({
                            app_id: "ravencalc",
                            kind: ex.op === "plot" ? "plot" : "interactive",
                            request: {
                              operation: ex.op,
                              expression: ex.expr,
                              variable: ex.varName,
                              ...(ex.lower ? { lower: ex.lower, upper: ex.upper } : {}),
                              ...(ex.point ? { point: ex.point } : {}),
                            },
                            ...(ex.op === "plot"
                              ? { plot: null }
                              : {}),
                            _stamp: Date.now(),
                          })
                        }
                      >
                        {ex.label}
                      </button>
                    ))}
                  </div>

                  <RavenCalcWidget
                    key={activeSeed._stamp || "default"}
                    card={activeSeed}
                    standalone
                    onBalanceUpdate={(rem) => setWallet((p) => ({ ...p, balance_tokens: rem }))}
                    onOpenArtifact={setActiveArtifact}
                    onRequireAuth={() => navigateTo("/symonchat/?auth=signin&next=/calculate/", { spa: true })}
                    onRequireCredits={() => setPacksOpen(true)}
                    onCardUpdate={recordCardHistory}
                    onAskSymon={(promptText) => {
                      try {
                        sessionStorage.setItem("symon_handoff_v1", JSON.stringify({ text: promptText }));
                      } catch {
                        // ignore storage quota errors
                      }
                      navigateTo(user ? "/symonchat/" : "/", { spa: true });
                    }}
                  />

                  {history.length > 0 && (
                    <section className="rc-history-box" aria-label="Recent calculations">
                      <h2>Recent in this session</h2>
                      <div className="rc-history-list">
                        {history.map((h) => (
                          <button
                            key={h.id}
                            type="button"
                            className="rc-history-item"
                            onClick={() => setActiveSeed({ ...h.card, _stamp: Date.now() })}
                          >
                            <span className="mono">{h.expr}</span>
                            <span className="rc-history-res mono">{h.out}</span>
                          </button>
                        ))}
                      </div>
                    </section>
                  )}
                </>
              )}
            </div>
          </div>
          <ArtifactDrawer artifact={activeArtifact} onClose={() => setActiveArtifact(null)} />
        </div>
      </AppShell>

      <CreditsDialog
        open={packsOpen}
        onClose={() => setPacksOpen(false)}
        packs={packsData.packs || []}
        stripeMode={packsData.stripe?.mode || "unconfigured"}
        buyingPackId={buyingPack}
        manageBusy={manageBusy}
        subscription={wallet.subscription || null}
        message={packsMsg}
        onSelectPack={handleBuyPack}
        onManageSubscription={handleManageSubscription}
      />
    </div>
  );
}
