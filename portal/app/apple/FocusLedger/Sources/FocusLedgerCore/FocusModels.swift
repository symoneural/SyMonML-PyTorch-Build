// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum RoundingIncrement: String, Codable, CaseIterable, Sendable, Identifiable {
    case none
    case oneMinute
    case sixMinutes
    case fifteenMinutes
    case thirtyMinutes

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .none: return "Exact (1s)"
        case .oneMinute: return "1 min"
        case .sixMinutes: return "6 min (0.1h)"
        case .fifteenMinutes: return "15 min (0.25h)"
        case .thirtyMinutes: return "30 min (0.5h)"
        }
    }

    public var stepSeconds: Int {
        switch self {
        case .none: return 1
        case .oneMinute: return 60
        case .sixMinutes: return 360
        case .fifteenMinutes: return 900
        case .thirtyMinutes: return 1800
        }
    }

    /// Rounds billable duration up to the next increment boundary when > 0.
    public func roundSeconds(_ rawSeconds: Int) -> Int {
        let clamped = max(0, rawSeconds)
        guard clamped > 0, stepSeconds > 1 else { return clamped }
        let remainder = clamped % stepSeconds
        return remainder == 0 ? clamped : clamped + (stepSeconds - remainder)
    }
}

public enum FocusBlockType: String, Codable, CaseIterable, Sendable, Identifiable {
    case deepWork = "Deep Work"
    case clientSession = "Client Session"
    case admin = "Admin"
    case breakInterval = "Break"

    public var id: String { rawValue }

    public var defaultTargetMinutes: Int {
        switch self {
        case .deepWork: return 50
        case .clientSession: return 60
        case .admin: return 25
        case .breakInterval: return 15
        }
    }
}

public struct FocusProject: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public var name: String
    public var clientName: String
    public var hourlyRateCents: Int
    public var currencyCode: String
    public var defaultBillable: Bool
    public var isArchived: Bool
    public let createdAt: Date

    public init(
        id: String = UUID().uuidString,
        name: String,
        clientName: String,
        hourlyRateCents: Int,
        currencyCode: String = "USD",
        defaultBillable: Bool = true,
        isArchived: Bool = false,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.name = name
        self.clientName = clientName
        self.hourlyRateCents = max(0, hourlyRateCents)
        self.currencyCode = currencyCode.uppercased()
        self.defaultBillable = defaultBillable
        self.isArchived = isArchived
        self.createdAt = createdAt
    }

    public var hourlyRateDollars: Double {
        Double(hourlyRateCents) / 100.0
    }
}

public struct FocusSessionEntry: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let projectId: String
    public let projectName: String
    public let clientName: String
    public var taskTitle: String
    public var notes: String
    public let blockType: FocusBlockType
    public let startedAt: Date
    public let endedAt: Date
    public let activeSeconds: Int
    public let pausedSeconds: Int
    public let hourlyRateCents: Int
    public let currencyCode: String
    public var billable: Bool
    public var tags: [String]

    public init(
        id: String = UUID().uuidString,
        projectId: String,
        projectName: String,
        clientName: String,
        taskTitle: String,
        notes: String = "",
        blockType: FocusBlockType = .deepWork,
        startedAt: Date,
        endedAt: Date,
        activeSeconds: Int,
        pausedSeconds: Int = 0,
        hourlyRateCents: Int,
        currencyCode: String = "USD",
        billable: Bool = true,
        tags: [String] = []
    ) {
        self.id = id
        self.projectId = projectId
        self.projectName = projectName
        self.clientName = clientName
        self.taskTitle = taskTitle
        self.notes = notes
        self.blockType = blockType
        self.startedAt = startedAt
        self.endedAt = endedAt
        self.activeSeconds = max(0, activeSeconds)
        self.pausedSeconds = max(0, pausedSeconds)
        self.hourlyRateCents = max(0, hourlyRateCents)
        self.currencyCode = currencyCode.uppercased()
        self.billable = billable
        self.tags = tags
    }

    public func billableSeconds(rounding: RoundingIncrement) -> Int {
        guard billable else { return 0 }
        return rounding.roundSeconds(activeSeconds)
    }

    public func billableHours(rounding: RoundingIncrement) -> Double {
        Double(billableSeconds(rounding: rounding)) / 3600.0
    }

    public func amountCents(rounding: RoundingIncrement) -> Int {
        guard billable else { return 0 }
        let seconds = billableSeconds(rounding: rounding)
        let exactCents = (Double(seconds) * Double(hourlyRateCents)) / 3600.0
        return Int(exactCents.rounded())
    }
}
