import React from "react";

const PILLARS = [
  {
    tag: "01 · Core",
    title: "Native Transformer Stack",
    body: "Dedicated local Linux inference in Python, PyTorch, and CUDA C++ with zero third-party model lock-in.",
  },
  {
    tag: "02 · Adaptation",
    title: "Assistant-Masked SFT",
    body: "Continuous human teaching and assistant-only loss masking designed to improve replies without forgetting.",
  },
  {
    tag: "03 · Streaming",
    title: "Unbuffered SSE Delivery",
    body: "Direct token-by-token streaming from local compute with clean stop controls and accurate model labeling.",
  },
  {
    tag: "04 · Governance",
    title: "Reviewed Access & Metering",
    body: "Role-gated routes, self-hosted S3 checkpoints, and atomic prepaid token accounting via Stripe.",
  },
];

const TIERS = [
  {
    name: "Starter",
    price: "$5",
    tokens: "250,000 tokens",
    cta: "Get Starter",
    featured: false,
    items: [
      "Instant delivery via Stripe Checkout",
      "Real-time streamed SymonChat",
      "Per-message usage ledger",
    ],
  },
  {
    name: "Pro",
    price: "$15",
    tokens: "1,000,000 tokens",
    cta: "Choose Pro",
    featured: true,
    items: [
      "4× tokens for daily chat & code",
      "Multi-conversation history",
      "No forced monthly subscription",
    ],
  },
  {
    name: "Power",
    price: "$40",
    tokens: "3,000,000 tokens",
    cta: "Choose Power",
    featured: false,
    items: [
      "Lowest effective token rate",
      "Built for sustained workloads",
      "Instant top-ups anytime",
    ],
  },
];

export default function LandingPage() {
  return (
    <div className="landing-shell">
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <a className="brand" href="/">
            <span className="brand-mark">S</span>
            <span>SyMoNeuRaL</span>
          </a>
          <nav className="landing-links" aria-label="Primary">
            <a className="nav-link" href="#architecture">Overview</a>
            <a className="nav-link" href="#pricing">Pricing</a>
            <a className="nav-link" href="/symonchat/">SymonChat</a>
            <a className="btn btn-primary btn-sm" href="/administration/">Sign in</a>
          </nav>
        </div>
      </header>

      <main className="landing-main">
        <section className="hero-block">
          <div className="status-pill">
            <span className="status-dot ok" />
            <span>Sovereign Local AI · Active Build</span>
          </div>
          <h1>Sovereign AI, built from the weights up.</h1>
          <p>
            Dedicated local inference and custom model training paired with transparent,
            prepaid token access — no subscriptions, no cloud lock-in.
          </p>
          <div className="hero-actions">
            <a className="btn btn-primary" href="/symonchat/">Open SymonChat</a>
            <a className="btn" href="/administration/">Administration</a>
          </div>
        </section>

        <section className="preview-frame" aria-label="SymonChat preview">
          <div className="preview-bar">
            <span className="mono">symoneural.com/symonchat</span>
            <span>Illustrative preview</span>
          </div>
          <div className="preview-body">
            <div className="pv-user">What makes SyMoNeuRaL different from wrapper apps?</div>
            <div className="pv-asst">
              <span className="brand-mark">S</span>
              <div className="pv-asst-text">
                Every layer runs natively on dedicated hardware — custom PyTorch training,
                local C++ GGUF serving, atomic token accounting, and self-hosted artifact storage.
              </div>
            </div>
          </div>
        </section>

        <section id="architecture" className="section">
          <div className="section-head">
            <h2>Architecture</h2>
            <p>Four decoupled native subsystems.</p>
          </div>
          <div className="compact-grid-4">
            {PILLARS.map((p) => (
              <article className="compact-card" key={p.tag}>
                <div className="kicker">{p.tag}</div>
                <h3>{p.title}</h3>
                <p>{p.body}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="pricing" className="section">
          <div className="section-head">
            <h2>Prepaid Token Packs</h2>
            <p>Pay only for tokens you use in SymonChat.</p>
          </div>
          <div className="pricing-grid">
            {TIERS.map((t) => (
              <div className={`tier-card ${t.featured ? "featured" : ""}`} key={t.name}>
                <div className="tier-top">
                  <span className="tier-name">{t.name}</span>
                  {t.featured && <span className="tier-tag">Best value</span>}
                </div>
                <div className="tier-price">{t.price}</div>
                <div className="tier-tokens">{t.tokens}</div>
                <ul className="tier-list">
                  {t.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
                <a className={`btn ${t.featured ? "btn-primary" : ""}`} href="/symonchat/">
                  {t.cta}
                </a>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <div className="landing-footer-inner">
          <span>© 2026 SyMoNeuRaL · SymonSaysLLC</span>
          <div className="landing-footer-links">
            <a href="/symonchat/">SymonChat</a>
            <a href="/administration/">Administration</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
