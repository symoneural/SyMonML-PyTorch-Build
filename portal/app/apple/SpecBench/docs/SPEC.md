# SpecBench — Product Specification

- **Application ID:** `specbench` (`com.symonsays.specbench`) · **Version:** `1.0 (1)`
- **Target Devices:** iPhone 16 Pro (iOS 17+) & iPad (iPadOS 17+ universal orientations)
- **Customer Problem:** Engineers, technicians, RF/embedded builders, and STEM students face bloated, ad-heavy, subscription-gated calculators that stop working inside metal labs, planes, or field deployments where connectivity is unavailable.
- **Core Features (100% Offline Deterministic Core):**
  1. **Unit & Dimension Matrix (`UnitDimensionEngine`):** Simultaneous conversion across 8 dimensions (Length, Mass, affine Temperature, Pressure, Torque/Energy, Flow Rate, Electrical, Throughput).
  2. **Engineering Formula Solvers (`EngineeringFormulasEngine`):** Ohm/DC Power (solve any 2 inputs), RF dBm/Watts/50Ω Vrms + Free-Space Path Loss, Worst-Case & RSS (3σ) Mechanical Tolerance Stackup, Thermal Junction/CFM budget.
  3. **32-Bit Register & Symbolic CAS (`BitfieldAndRavenTabView`):** Instant decimal/0xHex/0bBinary register bitfield decoding + byte-swap + optional live `RavenCalc` symbolic calculus integration (`/api/ravencalc/compute` via `SymonKit`).
  4. **Offline Engineering Notebook:** Persisted calculation history searchable offline with instant CSV & Markdown Share Sheet export.
