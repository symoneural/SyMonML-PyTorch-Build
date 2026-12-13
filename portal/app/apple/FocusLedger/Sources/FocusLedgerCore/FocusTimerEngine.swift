// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum TimerPhase: String, Codable, Equatable, Sendable {
    case idle
    case running
    case paused
}

public enum FocusTimerError: Error, LocalizedError, Equatable, Sendable {
    case alreadyActive
    case notRunning
    case notPaused
    case noActiveSession
    case emptyTaskTitle
    case invalidTargetDuration

    public var errorDescription: String? {
        switch self {
        case .alreadyActive:
            return "A focus timer is already active. Pause or stop it before starting a new block."
        case .notRunning:
            return "Timer is not currently running."
        case .notPaused:
            return "Timer is not currently paused."
        case .noActiveSession:
            return "No active timer session to finalize."
        case .emptyTaskTitle:
            return "Enter a task or block label before starting the timer."
        case .invalidTargetDuration:
            return "Target time-block duration must be greater than zero seconds."
        }
    }
}

public struct ActiveTimerState: Codable, Equatable, Sendable {
    public var phase: TimerPhase
    public var projectId: String
    public var taskTitle: String
    public var notes: String
    public var blockType: FocusBlockType
    public var targetDurationSeconds: Int?
    public var billable: Bool
    public var tags: [String]
    public var startedAt: Date?
    public var lastResumedAt: Date?
    public var lastPausedAt: Date?
    public var accumulatedActiveSeconds: Int
    public var accumulatedPausedSeconds: Int

    public init(
        phase: TimerPhase = .idle,
        projectId: String = "",
        taskTitle: String = "",
        notes: String = "",
        blockType: FocusBlockType = .deepWork,
        targetDurationSeconds: Int? = nil,
        billable: Bool = true,
        tags: [String] = [],
        startedAt: Date? = nil,
        lastResumedAt: Date? = nil,
        lastPausedAt: Date? = nil,
        accumulatedActiveSeconds: Int = 0,
        accumulatedPausedSeconds: Int = 0
    ) {
        self.phase = phase
        self.projectId = projectId
        self.taskTitle = taskTitle
        self.notes = notes
        self.blockType = blockType
        self.targetDurationSeconds = targetDurationSeconds
        self.billable = billable
        self.tags = tags
        self.startedAt = startedAt
        self.lastResumedAt = lastResumedAt
        self.lastPausedAt = lastPausedAt
        self.accumulatedActiveSeconds = max(0, accumulatedActiveSeconds)
        self.accumulatedPausedSeconds = max(0, accumulatedPausedSeconds)
    }

    public static let idle = ActiveTimerState()
}

/// Deterministic offline timer state machine.
/// All transitions take an explicit timestamp `now` so elapsed time survives app termination,
/// device reboots, and unit tests without relying on background polling loops.
public enum FocusTimerEngine {
    public static func start(
        state: ActiveTimerState,
        projectId: String,
        taskTitle: String,
        notes: String = "",
        blockType: FocusBlockType = .deepWork,
        targetDurationSeconds: Int? = nil,
        billable: Bool = true,
        tags: [String] = [],
        now: Date = Date()
    ) throws -> ActiveTimerState {
        guard state.phase == .idle else {
            throw FocusTimerError.alreadyActive
        }
        let trimmedTitle = taskTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedTitle.isEmpty else {
            throw FocusTimerError.emptyTaskTitle
        }
        if let target = targetDurationSeconds, target <= 0 {
            throw FocusTimerError.invalidTargetDuration
        }

        return ActiveTimerState(
            phase: .running,
            projectId: projectId,
            taskTitle: trimmedTitle,
            notes: notes.trimmingCharacters(in: .whitespacesAndNewlines),
            blockType: blockType,
            targetDurationSeconds: targetDurationSeconds,
            billable: billable,
            tags: tags.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty },
            startedAt: now,
            lastResumedAt: now,
            lastPausedAt: nil,
            accumulatedActiveSeconds: 0,
            accumulatedPausedSeconds: 0
        )
    }

    public static func pause(state: ActiveTimerState, now: Date = Date()) throws -> ActiveTimerState {
        guard state.phase == .running else {
            throw FocusTimerError.notRunning
        }
        var next = state
        if let resumed = state.lastResumedAt {
            let delta = max(0, Int(now.timeIntervalSince(resumed).rounded(.down)))
            next.accumulatedActiveSeconds += delta
        }
        next.phase = .paused
        next.lastResumedAt = nil
        next.lastPausedAt = now
        return next
    }

    public static func resume(state: ActiveTimerState, now: Date = Date()) throws -> ActiveTimerState {
        guard state.phase == .paused else {
            throw FocusTimerError.notPaused
        }
        var next = state
        if let paused = state.lastPausedAt {
            let delta = max(0, Int(now.timeIntervalSince(paused).rounded(.down)))
            next.accumulatedPausedSeconds += delta
        }
        next.phase = .running
        next.lastPausedAt = nil
        next.lastResumedAt = now
        return next
    }

    public static func elapsedActiveSeconds(for state: ActiveTimerState, at now: Date = Date()) -> Int {
        switch state.phase {
        case .idle:
            return 0
        case .paused:
            return state.accumulatedActiveSeconds
        case .running:
            guard let resumed = state.lastResumedAt else { return state.accumulatedActiveSeconds }
            let liveDelta = max(0, Int(now.timeIntervalSince(resumed).rounded(.down)))
            return state.accumulatedActiveSeconds + liveDelta
        }
    }

    public static func elapsedPausedSeconds(for state: ActiveTimerState, at now: Date = Date()) -> Int {
        switch state.phase {
        case .idle, .running:
            return state.accumulatedPausedSeconds
        case .paused:
            guard let paused = state.lastPausedAt else { return state.accumulatedPausedSeconds }
            let liveDelta = max(0, Int(now.timeIntervalSince(paused).rounded(.down)))
            return state.accumulatedPausedSeconds + liveDelta
        }
    }

    public static func remainingTargetSeconds(for state: ActiveTimerState, at now: Date = Date()) -> Int? {
        guard state.phase != .idle, let target = state.targetDurationSeconds else { return nil }
        return target - elapsedActiveSeconds(for: state, at: now)
    }

    public static func isOverTarget(for state: ActiveTimerState, at now: Date = Date()) -> Bool {
        guard let remaining = remainingTargetSeconds(for: state, at: now) else { return false }
        return remaining < 0
    }

    public static func stopAndFinalize(
        state: ActiveTimerState,
        project: FocusProject,
        now: Date = Date()
    ) throws -> (entry: FocusSessionEntry, nextState: ActiveTimerState) {
        guard state.phase != .idle, let started = state.startedAt else {
            throw FocusTimerError.noActiveSession
        }
        let activeSecs = elapsedActiveSeconds(for: state, at: now)
        let pausedSecs = elapsedPausedSeconds(for: state, at: now)
        let effectiveEnd = max(started, now)

        let entry = FocusSessionEntry(
            projectId: project.id,
            projectName: project.name,
            clientName: project.clientName,
            taskTitle: state.taskTitle,
            notes: state.notes,
            blockType: state.blockType,
            startedAt: started,
            endedAt: effectiveEnd,
            activeSeconds: activeSecs,
            pausedSeconds: pausedSecs,
            hourlyRateCents: project.hourlyRateCents,
            currencyCode: project.currencyCode,
            billable: state.billable,
            tags: state.tags
        )
        return (entry, .idle)
    }

    public static func discard() -> ActiveTimerState {
        .idle
    }

    public static func formatClock(_ totalSeconds: Int) -> String {
        let sign = totalSeconds < 0 ? "-" : ""
        let clamped = abs(totalSeconds)
        let hours = clamped / 3600
        let minutes = (clamped % 3600) / 60
        let seconds = clamped % 60
        return String(format: "%@%02d:%02d:%02d", sign, hours, minutes, seconds)
    }

    public static func formatCompactDuration(_ totalSeconds: Int) -> String {
        let clamped = max(0, totalSeconds)
        let hours = clamped / 3600
        let minutes = (clamped % 3600) / 60
        if hours > 0 {
            return "\(hours)h \(minutes)m"
        }
        let seconds = clamped % 60
        if minutes > 0 {
            return "\(minutes)m \(seconds)s"
        }
        return "\(seconds)s"
    }
}
