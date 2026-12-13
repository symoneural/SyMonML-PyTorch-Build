# LocalPulse — Product Specification

- **Application ID:** `localpulse` (`com.symonsays.localpulse`) · **Version:** `1.0 (1)`
- **Target Devices:** iPhone (iOS 17+) & iPad (iPadOS 17+ universal orientations)
- **Customer Problem:** Self-hosters, homelab operators, and local AI developers need a fast, privacy-respecting mobile monitor for LAN endpoint latency, TLS certificate expiry, JSON payload drift, and local GPU server health without cloud SaaS agents or recurring subscriptions.
- **Core Features:**
  1. **Endpoint Latency & Health Prober (`EndpointProbeEngine`):** Concurrent HTTP/HTTPS endpoint checks with latency percentiles (p50/p95/p99), jitter, uptime ratio, status code validation, and LAN/private-subnet classification.
  2. **TLS Certificate Expiry & Risk Evaluator (`TLSCertificateEngine`):** Evaluates certificate chain validity, days-to-expiry severity tiers (`healthy`, `warning`, `critical`, `expired`), SAN/hostname matching, and TLS protocol posture.
  3. **JSON Diff Snapshots (`JSONDiffEngine`):** Canonicalizes JSON health responses, flattens nested object/array paths, and computes deterministic added/removed/changed field diffs across snapshots for instant regression detection.
  4. **Local Watchlist Store & Optional SymonControl Node Summary (`PulseWatchlistStore` + `SymonKit`):** Persisted offline endpoint watchlist and probe history with CSV/Markdown export, plus optional live `SymonControl` GPU/host telemetry via `SymonAPIClient.fetchAdminOpsOverview()`.
