# ASIC Mining Profitability, Break-Even & Developer-Fee Revenue Model

<!-- LIVE_PROFIT_MATRIX_START -->
## Live Tariff Snapshot @ $0.045/kWh (2026-12-13T13:41:14Z)

| Profile | Hashrate | Power | Efficiency | Net Profit / Day | Break-Even Tariff | DevFee (Locked) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Antminer S19k Pro (Stock 23.0 J/TH) | 120.0 TH/s | 2760.0 W | 23.0 J/TH | $-0.297 | $0.0405/kWh | 0 bps |
| Antminer S19k Pro (Symon Low-Power ~19.5 J/TH) | 100.0 TH/s | 1950.0 W | 19.5 J/TH | $0.130 | $0.0478/kWh | 0 bps |
| Antminer S19j / XC7010 (Symon Tuned ~25.5 J/TH) | 96.0 TH/s | 2448.0 W | 25.5 J/TH | $-0.497 | $0.0365/kWh | 0 bps |
| Whatsminer M60S (Stock API-Managed ~18.5 J/TH) | 186.0 TH/s | 3441.0 W | 18.5 J/TH | $0.443 | $0.0504/kWh | 0 bps |
| Antminer S21 (API-Managed ~17.5 J/TH) | 200.0 TH/s | 3500.0 W | 17.5 J/TH | $0.692 | $0.0532/kWh | 0 bps |
| Bitaxe Gamma 601 (~15.0 J/TH Home/Dev) | 1.2 TH/s | 18.0 W | 15.0 J/TH | $0.007 | $0.0621/kWh | 0 bps |
<!-- LIVE_PROFIT_MATRIX_END -->


**Snapshot Basis (2026-12-12):** `BTC = \$48,069.31` · `Difficulty = 134.68T` · `Hashprice = \$0.02244 / TH / day`  
**Important:** All tables reflect instantaneous math at `2026-12-12`. **Do not project these numbers as guaranteed income.**

---

## 1. Per-Miner Net Daily Economics by Electricity Tariff (24h/day, 100% Uptime Assumption)

Formula: `Net_USD_Day = (Hashrate_TH * 0.02244) - ((Power_W / 1000) * 24 * Tariff_kWh)`

| Model | Gross/d | `@ \$0.03/kWh` | `@ \$0.05/kWh` | `@ \$0.07/kWh` | Break-Even Tariff |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Antminer S21 XP** (`270T`, `3645W`, `13.5 J/TH`) | `\$6.06` | **`+\$3.44/d`** | **`+\$1.69/d`** | `-\$0.06/d` | **`\$0.069/kWh`** |
| **Antminer S21** (`200T`, `3500W`, `17.5 J/TH`) | `\$4.49` | **`+\$1.97/d`** | **`+\$0.29/d`** | `-\$1.39/d` | **`\$0.053/kWh`** |
| **Whatsminer M60S** (`186T`, `3441W`, `18.5 J/TH`) | `\$4.17` | **`+\$1.69/d`** | **`+\$0.04/d`** | `-\$1.61/d` | **`\$0.051/kWh`** |
| **Avalon A1566** (`185T`, `3420W`, `18.5 J/TH`) | `\$4.15` | **`+\$1.69/d`** | **`+\$0.05/d`** | `-\$1.60/d` | **`\$0.051/kWh`** |
| **Antminer S19k Pro Stock** (`120T`, `2760W`, `23.0 J/TH`) | `\$2.69` | **`+\$0.70/d`** | `-\$0.62/d` | `-\$1.94/d` | **`\$0.041/kWh`** |
| **S19k Pro w/ Symon Low-W Tune `[Est]`** (`96T`, `1872W`, `19.5 J/TH`) | `\$2.15` | **`+\$0.81/d`** | `-\$0.09/d` | `-\$0.99/d` | **`\$0.048/kWh`** |
| **Whatsminer M50** (`114T`, `3306W`, `29.0 J/TH`) | `\$2.56` | `+\$0.18/d` | `-\$1.41/d` | `-\$3.00/d` | **`\$0.032/kWh`** |
| **Bitaxe Gamma 601** (`1.2T`, `17W`, `14.2 J/TH`) | `\$0.027` | `+\$0.015/d` | `+\$0.007/d` | `-\$0.002/d` | **`\$0.066/kWh`** |

---

## 2. Customer Savings vs. Proposed Developer Fee (Why Net-Gain Alignment Wins)

Notice why stock `S19k Pro` at `\$0.04/kWh` (`\$2.69 - \$2.65 = +\$0.04/d`) looks marginal, whereas tuned down-voltage `96T @ 1872W` (`\$2.15 - \$1.80 = +\$0.35/d`) **multiplies customer daily profit by +\$0.31/day (an ~8.7x profit uplift under tight tariffs!)**:

- If a vendor charges a **fixed `2.5%` gross dev fee** (`\$0.054/d` on `\$2.15`), Customer keeps `\$0.30/d` (+`\$0.26/d` better than stock!).
- **Symon Advantage ("Net-Positive Guarantee" Tiered Fee, `1.8%` / 180 bps capped `[Proposal]`):**
  - Costs customer `\$0.039/d` on a `96T` S19k Pro — **~6.7x smaller than the `\$0.26–\$0.31/d` power savings generated**.
  - On **10,000 managed S19k Pro / S21 class units**, a `1.8%` disclosed dev fee equals `[Estimate]` **\$390–\$800 / day (`\$11.7k–\$24k / month`)**, whereas a **Symon Mining Control SaaS tier (`\$2.00 / stock-locked miner / month`)** adds `[Estimate]` **\$20,000 / month** on firmware-locked fleets without needing root flash!
