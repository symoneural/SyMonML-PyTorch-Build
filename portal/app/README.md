# Portal Native Apps (`portal/app/`)

First-party native clients and edge companion packages for **SymonStack** (`SyMoNeuRaL` / `SymonSaysLLC`).

- **`apple/`**: Native Apple Swift / SwiftUI workspace (`SymonKit`, `Symoneural`, `RavenCalc`, `SymonSays`, and `SymoNeuralTVRestream`) built against the SymonStack FastAPI engine (`http://127.0.0.1:9100` locally or `https://symoneural.com` over TLS).

Architecture rule: all native clients under `portal/app/` speak HTTP/SSE to the `engine/` service (`:9100`) or `bridges/`; they never import `engine/` internals or vendor third-party weights/SDK binaries inside Git.
