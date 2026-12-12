# SigilCraft — Product Specification

- **Application ID:** `sigilcraft` (`com.symonsays.sigilcraft`) · **Version:** `1.0 (1)`
- **Target Devices:** iPhone 16 Pro (iOS 17+) & iPad (iPadOS 17+ adaptive regular-width split layout)
- **Customer Problem:** Digital creators, journalers, Discord users, and iMessage sticker makers face \$6–\$10/month subscription paywalls just to strip photo backgrounds, add vinyl die-cut borders, or build clean SVG badges without uploading personal images to third-party tracking servers.
- **Solution & Core Features:**
  1. **Vector Sigil Studio (`CanvasStudioView`):** Parametric geometric badge/emblem creator (6 presets, configurable sides/rings/rotation/stroke/die-cut border/palettes) exporting 512px SVG markup & 1024px transparent PNGs offline.
  2. **Offline Border-Connected Matte Cutout (`SigilMatteEngine`):** Pure-Swift chroma-key processor porting Symon's border flood-fill topology (preserves interior holes), perimeter despill, light edge feather, and die-cut border vinyl wrapping directly on photos via `PHPickerViewController` + bundled calibration sprite.
  3. **Persistent Sticker Vault:** Local `FileManager` Application Support index + binary RGBA persistence with instant search, favorite toggling, deletion, and optional Symon Cloud AI `/api/sigils/render` integration when signed in.
- **Competitor Differentiation:** Zero recurring subscription, works 100% offline with zero data collection by default, preserves enclosed interior holes (unlike naive global color-threshold cutouts), and supports raw SVG export alongside 1024px transparent PNG.
