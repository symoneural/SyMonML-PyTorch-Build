# FocusLedger — Product Specification

- **Application ID:** `focusledger` (`com.symonsays.focusledger`) · **Version:** `1.0 (1)`
- **Target Devices:** iPhone (iOS 17+) & iPad (iPadOS 17+ universal orientations)
- **Customer Problem:** Contractors, freelancers, and indie makers reject \$8–\$15/mo recurring SaaS timers when all they need is dependable offline time-blocking, accurate billable hourly rollups, and clean CSV/Markdown client invoice exports.
- **Core Features (100% Offline Deterministic Core):**
  1. **Offline Persistent Timer State Machine (`FocusTimerEngine`):** Timestamp-anchored start/pause/resume/finalize state machine persisted atomically to disk so active focus blocks survive app termination and device restarts with zero background battery drain.
  2. **Hourly Billable Rollups (`FocusLedgerAnalytics`):** Exact integer-cent monetary math with configurable billing rounding increments (`Exact`, `1 min`, `6 min / 0.1h`, `15 min / 0.25h`, `30 min / 0.5h`) rolled up by client and project.
  3. **CSV & Markdown Client Timesheet Export (`FocusLedgerExporter`):** RFC 4180 CSV with spreadsheet formula-injection neutralization and executive Markdown timesheets with client rollups, invoice reference header, and itemized session logs via iOS Share Sheet.
  4. **Project & Rate Directory (`FocusLedgerRepository`):** Manage multiple clients, hourly rates, currencies, default billable flags, and manual retroactive time-block logging—100% on-device JSON with zero accounts or cloud lock-in.
