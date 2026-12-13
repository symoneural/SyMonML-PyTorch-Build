---
name: frontend-design-and-ui
description: >-
  Implement accessible, editorial React 19 + Vite UIs preserving SyMoNeuRaL typography, warm charcoal surfaces, and mobile fit.
license: SymonSaysLLC Proprietary License 1.0
---

# frontend-design-and-ui

## Permissions Required
- **Classification:** Class A (portal/web workspace)

## Verified SymonStack References
- `portal/web/src/styles/apple-dark.css`
- `portal/web/src/components/RichMessageRenderer.jsx`
- `portal/web/src/pages/SymonChatPage.jsx`
- `.agents/skills/symoneural-architecture/SKILL.md`

## Procedure
1. Reuse shared CSS tokens (`#171715` / `#eceae4` / restrained green & amber accents), KaTeX math rendering, and responsive drawer navigation.
2. Keep customer navigation minimal and admin routes strictly gated (`portal/web/src/nav/destinations.js`), extracting feature hooks/components instead of growing mega-pages or monolithic stylesheets.
3. Build cleanly in isolated temp `--outDir` before promoting to live `portal/web/dist`.

## Verification Step
```bash
/usr/local/bin/node /home/google/SymonStack/portal/web/node_modules/vite/bin/vite.js build --outDir /tmp/symon-web-verify
```
