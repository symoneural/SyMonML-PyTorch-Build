// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct PulseWorkspaceState: Codable, Equatable, Sendable {
    public var targets: [EndpointTarget]
    public var samples: [ProbeSample]
    public var snapshots: [JSONSnapshot]

    public init(
        targets: [EndpointTarget] = EndpointProbeEngine.defaultTargets,
        samples: [ProbeSample] = [],
        snapshots: [JSONSnapshot] = []
    ) {
        self.targets = targets
        self.samples = samples
        self.snapshots = snapshots
    }
}

public final class PulseWatchlistStore {
    public let fileURL: URL
    private let fm: FileManager

    public init(fileURL: URL? = nil, fileManager: FileManager = .default) {
        self.fm = fileManager
        if let fileURL {
            self.fileURL = fileURL
        } else {
            let base = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? fileManager.temporaryDirectory
            self.fileURL = base
                .appendingPathComponent("LocalPulse", isDirectory: true)
                .appendingPathComponent("watchlist.json", isDirectory: false)
        }
    }

    public func loadState() -> PulseWorkspaceState {
        guard fm.fileExists(atPath: fileURL.path),
              let data = try? Data(contentsOf: fileURL),
              let state = try? JSONDecoder().decode(PulseWorkspaceState.self, from: data) else {
            return PulseWorkspaceState()
        }
        return state
    }

    public func saveState(_ state: PulseWorkspaceState) throws {
        try fm.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        try enc.encode(state).write(to: fileURL, options: [.atomic])
    }

    @discardableResult
    public func upsertTarget(_ target: EndpointTarget) throws -> PulseWorkspaceState {
        var state = loadState()
        if let idx = state.targets.firstIndex(where: { $0.id == target.id }) {
            state.targets[idx] = target
        } else {
            state.targets.insert(target, at: 0)
        }
        try saveState(state)
        return state
    }

    @discardableResult
    public func deleteTarget(id: String) throws -> PulseWorkspaceState {
        var state = loadState()
        state.targets.removeAll { $0.id == id }
        state.samples.removeAll { $0.targetID == id }
        try saveState(state)
        return state
    }

    @discardableResult
    public func recordSample(_ sample: ProbeSample, maxSamplesPerTarget: Int = 50) throws -> PulseWorkspaceState {
        var state = loadState()
        state.samples.insert(sample, at: 0)
        var counts: [String: Int] = [:]
        state.samples = state.samples.filter { item in
            let next = (counts[item.targetID] ?? 0) + 1
            counts[item.targetID] = next
            return next <= maxSamplesPerTarget
        }
        try saveState(state)
        return state
    }

    @discardableResult
    public func saveSnapshot(_ snapshot: JSONSnapshot, maxSnapshots: Int = 40) throws -> PulseWorkspaceState {
        var state = loadState()
        state.snapshots.insert(snapshot, at: 0)
        if state.snapshots.count > maxSnapshots {
            state.snapshots = Array(state.snapshots.prefix(maxSnapshots))
        }
        try saveState(state)
        return state
    }

    @discardableResult
    public func deleteSnapshot(id: String) throws -> PulseWorkspaceState {
        var state = loadState()
        state.snapshots.removeAll { $0.id == id }
        try saveState(state)
        return state
    }

    public static func exportCSV(targets: [EndpointTarget], samples: [ProbeSample]) -> String {
        let nameByID = Dictionary(uniqueKeysWithValues: targets.map { ($0.id, $0.name) })
        let urlByID = Dictionary(uniqueKeysWithValues: targets.map { ($0.id, $0.urlString) })
        func esc(_ s: String) -> String {
            "\"\(s.replacingOccurrences(of: "\"", with: "\"\""))\""
        }
        var lines = ["timestamp_utc,target_name,url,health,status_code,latency_ms,payload_bytes,error"]
        for s in samples {
            let row = [
                s.timestampISO8601,
                nameByID[s.targetID] ?? s.targetID,
                urlByID[s.targetID] ?? "",
                s.health.rawValue,
                s.statusCode.map(String.init) ?? "",
                String(format: "%.2f", s.latencyMs),
                String(s.payloadBytes),
                s.errorMessage ?? "",
            ]
            lines.append(row.map(esc).joined(separator: ","))
        }
        return lines.joined(separator: "\n") + "\n"
    }

    public static func exportMarkdown(targets: [EndpointTarget], samples: [ProbeSample]) -> String {
        let nameByID = Dictionary(uniqueKeysWithValues: targets.map { ($0.id, $0.name) })
        var lines = [
            "# LocalPulse Endpoint Probe Report",
            "",
            "| Timestamp | Target | Health | Status | Latency (ms) | Bytes |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for s in samples {
            let name = (nameByID[s.targetID] ?? s.targetID).replacingOccurrences(of: "|", with: "/")
            let status = s.statusCode.map(String.init) ?? "ERR"
            lines.append(
                "| \(s.timestampISO8601) | \(name) | \(s.health.rawValue) | \(status) | \(String(format: "%.1f", s.latencyMs)) | \(s.payloadBytes) |"
            )
        }
        return lines.joined(separator: "\n") + "\n"
    }
}
