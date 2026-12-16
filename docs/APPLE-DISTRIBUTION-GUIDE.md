# Apple Distribution & Compliance Guide (`SyMoNeuRaL` vs `SymonControl`)

**Branch:** `dev/apple-and-app-portfolio` (isolated from live `main`)  
**Last Verified:** 2026-12-12  

---

## 1. Separated Application Architecture

All shared networking, SSE streaming, customer wallet/auth/feedback types, and admin telemetry models live in `portal/app/apple/SymonKit` (`Sources/SymonKit` and `Sources/SymonInference`).

| App | Source Directory | Bundle ID | Audience | Build Output (`scripts/install_ios_portfolio.sh`) |
| --- | --- | --- | --- | --- |
| **SyMoNeuRaL** | `portal/app/apple/Symoneural` | `com.symonsays.symoneural` | Public AI Assistant customers | `/home/google/SymonBuilds/SyMoNeuRaL.ipa` (`3.8 MB` dev build) |
| **SymonControl** | `portal/app/apple/SymonControl` | `com.symonsays.control` | Private admin (`Ben` / `Garrett`) | `/home/google/SymonBuilds/SymonControl-candidate.ipa` (`4.9 MB` dev build) |

> **Working Binary Preserved:** `/home/google/SymonBuilds/SymonControl.ipa` (`sha256: eb374405cefc58df20703b97380355a84022232f9951f8e44b0358e24e1657db`) was **not overwritten** by candidate builds.

### Target Separation Highlights
- **`SyMoNeuRaL` (`com.symonsays.symoneural`)** exposes **only** customer-facing endpoints via `SymonCustomerClient`:
  - `GET /api/auth/me`, `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/logout`
  - `GET /api/billing/packs`, `GET /api/billing/balance`
  - `POST /api/conversations`, `GET /api/conversations`, `POST /api/chat` (SSE), `POST /api/images`, `POST /api/sigils`, `/api/sigils/sticker`, `/api/openmcp`
  - `/api/feedback` (`/suggest` zero-token feedback submission)
  - Contains **zero** admin routes (`/api/admin/*`, `/api/training/*`, `/api/inputs/*`) in UI navigation.
- **`SymonControl` (`com.symonsays.control`)** contains full private operator tooling:
  - `Ops` (`Operations`, GPUs, services, systemd/storage telemetry), `Training` (`LoRA`, telemetry, metrics), `Symon Chat`, `IDE Bridge`, and the new **`Admin Console`** (`SymonAdminTelemetry`, `/api/admin/billing/summary`, `/api/admin/billing/stripe-readiness`, manual token grants, feedback triage, and `customer_chat_enabled` kill-switch).

---

## 2. Apple App Store & Payment Compliance Checklist

### A. In-App Purchases & Stripe (App Review Guidelines `3.1.1` & `3.1.3(b)`)
1. **Do NOT link or embed Stripe Checkout inside the public iOS App Store build of `SyMoNeuRaL`.** Digital AI token credits consumed inside an iOS app constitute digital goods unlocked inside the app; linking out to Stripe Checkout or embedding a Stripe WebView without qualifying external-purchase entitlements risks immediate `3.1.1` rejection.
2. **Current Safe Behavior:** `PublicAccountView` lists available token tiers cleanly without opening Stripe Checkout or mentioning external payment URLs (`com.symonsays.symoneural` keeps billing consumption multi-platform per `3.1.3(b)`).
3. **Launch Path for Paid In-App Purchases on iOS:**
   - Register consumable IAP product IDs (`com.symonsays.symoneural.tokens.starter`, `.pro`, `.studio`, matching `/api/billing/packs`) in App Store Connect.
   - Add `StoreKit 2` (`Product.products(for:)`, `product.purchase()`) in `Symoneural`.
   - Implement `POST /api/billing/apple/verify-transaction` on `engine/api/app.py` to validate signed App Store Server API JWS transactions idempotently against `transaction.originalTransactionID` / `transactionId` and credit `ledger` atomically.

### B. Account Creation & In-App Account Deletion (Guideline `5.1.1(v)`)
- **Required Blocker Before Public App Store Submission:** Because `SyMoNeuRaL` allows in-app user registration (`POST /api/auth/register`), Apple requires an equally prominent **in-app account deletion** flow (`Delete Account`) that permanently deletes or anonymizes the user's PII and sessions.
- Currently `engine/api/app.py` exposes `GET /api/auth/me` and `POST /api/auth/logout`, **not** `DELETE /api/auth/me`. Implementing `DELETE /api/auth/me` (plus confirmation UI in `PublicAccountView.swift`) is required before public App Store review.

### C. Privacy Manifests & Usage Descriptions (`PrivacyInfo.xcprivacy` / `Info.plist`)
- **`Symoneural/PrivacyInfo.xcprivacy`** declares:
  - `NSPrivacyTracking = false`
  - `NSPrivacyCollectedDataTypes`: `NSPrivacyCollectedDataTypeEmailAddress` (linked to user, non-tracking, App Functionality)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`)
- **`SymonControl/PrivacyInfo.xcprivacy`** declares `NSPrivacyTracking = false` and `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`).
- **`Symoneural/Info.plist`** uses `PHPickerViewController` (`SigilPhotoPicker`) for out-of-process photo selection (zero full-library authorization prompt needed on iOS), alongside `NSPhotoLibraryUsageDescription` and `NSLocalNetworkUsageDescription` with `NSAllowsLocalNetworking = true`.
- **Export Compliance:** Standard HTTPS (`ITSAppUsesNonExemptEncryption = false` recommended in `Info.plist` before App Store Connect submission).

---

## 3. Recommended Distribution Channels

| App | Recommended Distribution | Rationale |
| --- | --- | --- |
| **`SyMoNeuRaL`** | **TestFlight -> Public App Store** | Public consumer app. Cleanly separated bundle ID & UI; add `DELETE /api/auth/me` + StoreKit 2 IAP before public submission. |
| **`SymonControl`** | **TestFlight Internal-Only (or Ad-Hoc / Unlisted Private)** | Private operator console exposing `/api/admin/*`, GPU control, training jobs, feedback moderation, and manual token grants. **Never** publish `SymonControl` to the public App Store. |

---

## 4. Reproducible Linux Cross-Build Workflow (`xtool` + Darwin SDK)

On the Symon host (`Linux x86_64`), both IPAs build cleanly via Swift 6.4 + `xtool`:

```bash
bash /home/google/SymonStack/scripts/install_ios_portfolio.sh --build-only
```

Note that Linux `xtool` bundles `iPhoneOS27.2.sdk` without the `_PhotosUI_SwiftUI` cross-import overlay (`PhotosPicker`), so `PublicToolsAndSuggestViews.swift` intentionally wraps UIKit/PhotosUI `PHPickerViewController` (`SigilPhotoPicker`) for cross-compilation compatibility on both Xcode (macOS) and `xtool` (Linux). For signed TestFlight / App Store uploads (`.xcarchive` + notarized upload via `xcrun altool` / `Transporter`), run final Release archiving on macOS Xcode or Apple-signed `xtool` profile.
