// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct FocusLedgerSnapshot: Codable, Equatable, Sendable {
    public var projects: [FocusProject]
    public var entries: [FocusSessionEntry]
    public var activeTimer: ActiveTimerState
    public var rounding: RoundingIncrement
    public var defaultCurrencyCode: String

    public init(
        projects: [FocusProject] = FocusLedgerSnapshot.defaultProjects,
        entries: [FocusSessionEntry] = [],
        activeTimer: ActiveTimerState = .idle,
        rounding: RoundingIncrement = .sixMinutes,
        defaultCurrencyCode: String = "USD"
    ) {
        self.projects = projects
        self.entries = entries
        self.activeTimer = activeTimer
        self.rounding = rounding
        self.defaultCurrencyCode = defaultCurrencyCode
    }

    public static var defaultProjects: [FocusProject] {
        [
            FocusProject(
                id: "proj-client-retainer",
                name: "Client Retainer",
                clientName: "Acme Studio",
                hourlyRateCents: 15000,
                currencyCode: "USD",
                defaultBillable: true
            ),
            FocusProject(
                id: "proj-indie-product",
                name: "Indie Product Build",
                clientName: "Internal",
                hourlyRateCents: 12500,
                currencyCode: "USD",
                defaultBillable: false
            ),
        ]
    }
}

public final class FocusLedgerRepository {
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
                .appendingPathComponent("FocusLedger", isDirectory: true)
                .appendingPathComponent("ledger.json", isDirectory: false)
        }
    }

    public func load() -> FocusLedgerSnapshot {
        guard fm.fileExists(atPath: fileURL.path),
              let data = try? Data(contentsOf: fileURL) else {
            return FocusLedgerSnapshot()
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        if let decoded = try? decoder.decode(FocusLedgerSnapshot.self, from: data) {
            return decoded
        }
        return FocusLedgerSnapshot()
    }

    public func save(_ snapshot: FocusLedgerSnapshot) throws {
        try fm.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(snapshot)
        try data.write(to: fileURL, options: [.atomic])
    }
}
