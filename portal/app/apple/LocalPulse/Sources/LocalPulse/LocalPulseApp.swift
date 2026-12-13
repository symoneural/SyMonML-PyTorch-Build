// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import Observation
import SwiftUI
import LocalPulseCore
import SymonKit

enum PulseTheme {
    static let emerald = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    static let amber = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)
    static let crimson = Color(red: 0.88, green: 0.32, blue: 0.30)
    static let sky = Color(red: 88.0 / 255.0, green: 175.0 / 255.0, blue: 230.0 / 255.0)
    static let darkBg = Color(red: SymonPalette.bgRGB.red, green: SymonPalette.bgRGB.green, blue: SymonPalette.bgRGB.blue)
    static let darkSurface = Color(red: SymonPalette.surfaceRGB.red, green: SymonPalette.surfaceRGB.green, blue: SymonPalette.surfaceRGB.blue)

    static func healthColor(_ state: ProbeHealthState) -> Color {
        switch state {
        case .healthy: return emerald
        case .degraded: return amber
        case .down: return crimson
        }
    }

    static func tierColor(_ tier: TLSExpiryTier) -> Color {
        switch tier {
        case .healthy: return emerald
        case .warning: return amber
        case .critical, .expired: return crimson
        }
    }
}

@MainActor
@Observable
public final class LocalPulseStore {
    public let watchlist = PulseWatchlistStore()
    public var targets: [EndpointTarget] = []
    public var samples: [ProbeSample] = []
    public var snapshots: [JSONSnapshot] = []
    public var isProbing: Bool = false
    public var statusMessage: String?

    public var nodeOverview: AdminOpsOverviewResponse?
    public var isLoadingNode: Bool = false
    public var nodeError: String?

    public var darkMode: Bool {
        didSet { UserDefaults.standard.set(darkMode, forKey: "localpulse_dark_mode") }
    }
    public var symonHost: String {
        didSet { UserDefaults.standard.set(symonHost, forKey: "localpulse_symon_host") }
    }
    public var symonToken: String {
        didSet { UserDefaults.standard.set(symonToken, forKey: "localpulse_symon_token") }
    }

    public init() {
        if UserDefaults.standard.object(forKey: "localpulse_dark_mode") == nil {
            self.darkMode = true
        } else {
            self.darkMode = UserDefaults.standard.bool(forKey: "localpulse_dark_mode")
        }
        self.symonHost = UserDefaults.standard.string(forKey: "localpulse_symon_host") ?? "https://symoneural.com"
        self.symonToken = UserDefaults.standard.string(forKey: "localpulse_symon_token") ?? ""
        let loaded = watchlist.loadState()
        self.targets = loaded.targets
        self.samples = loaded.samples
        self.snapshots = loaded.snapshots
    }

    public func samples(for targetID: String) -> [ProbeSample] {
        samples.filter { $0.targetID == targetID }
    }

    public func latestSample(for targetID: String) -> ProbeSample? {
        samples.first { $0.targetID == targetID }
    }

    public func statistics(for targetID: String) -> LatencyStatistics {
        EndpointProbeEngine.computeStatistics(from: samples(for: targetID))
    }

    public func upsertTarget(_ target: EndpointTarget) {
        do {
            let state = try watchlist.upsertTarget(target)
            targets = state.targets
            statusMessage = "Saved \(target.name)"
        } catch {
            statusMessage = "Save error: \(error.localizedDescription)"
        }
    }

    public func deleteTarget(id: String) {
        if let state = try? watchlist.deleteTarget(id: id) {
            targets = state.targets
            samples = state.samples
        }
    }

    public func probeTarget(_ target: EndpointTarget) async {
        isProbing = true
        defer { isProbing = false }
        let sample = await EndpointProbeEngine.probe(target: target)
        if let state = try? watchlist.recordSample(sample) {
            samples = state.samples
        } else {
            samples.insert(sample, at: 0)
        }
        let codeLabel = sample.statusCode.map { "HTTP \($0)" } ?? "Unreachable"
        statusMessage = "\(target.name): \(codeLabel) in \(String(format: "%.0f ms", sample.latencyMs))"
    }

    public func probeAll() async {
        guard !targets.isEmpty else { return }
        isProbing = true
        defer { isProbing = false }
        let currentTargets = targets
        for target in currentTargets {
            let sample = await EndpointProbeEngine.probe(target: target)
            if let state = try? watchlist.recordSample(sample) {
                samples = state.samples
            }
        }
        statusMessage = "Probed \(currentTargets.count) endpoints"
    }

    public func saveSnapshot(targetID: String, label: String, rawJSON: String) {
        let snap = JSONSnapshot(targetID: targetID, label: label, rawJSON: rawJSON)
        do {
            let state = try watchlist.saveSnapshot(snap)
            snapshots = state.snapshots
            statusMessage = "Saved snapshot \(label)"
        } catch {
            statusMessage = "Snapshot error: \(error.localizedDescription)"
        }
    }

    public func deleteSnapshot(id: String) {
        if let state = try? watchlist.deleteSnapshot(id: id) {
            snapshots = state.snapshots
        }
    }

    public func refreshSymonNode() async {
        isLoadingNode = true
        nodeError = nil
        defer { isLoadingNode = false }
        do {
            let token = symonToken.trimmingCharacters(in: .whitespacesAndNewlines)
            let client = try SymonAPIClient(
                host: symonHost,
                bearerToken: token.isEmpty ? nil : token
            )
            nodeOverview = try await client.fetchAdminOpsOverview()
            statusMessage = "Synced SymonControl node telemetry"
        } catch {
            nodeError = error.localizedDescription
            statusMessage = "SymonControl sync failed"
        }
    }
}

@main
struct LocalPulseApp: App {
    @State private var store = LocalPulseStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                EndpointsTabView(store: store)
                    .tabItem { Label("Endpoints", systemImage: "waveform.path.ecg") }

                TLSCertsTabView()
                    .tabItem { Label("TLS Certs", systemImage: "lock.shield") }

                JSONDiffTabView(store: store)
                    .tabItem { Label("JSON Diff", systemImage: "doc.text.magnifyingglass") }

                NodeAndSettingsTabView(store: store)
                    .tabItem { Label("Node", systemImage: "server.rack") }
            }
            .preferredColorScheme(store.darkMode ? .dark : .light)
            .tint(PulseTheme.emerald)
        }
    }
}
#endif
