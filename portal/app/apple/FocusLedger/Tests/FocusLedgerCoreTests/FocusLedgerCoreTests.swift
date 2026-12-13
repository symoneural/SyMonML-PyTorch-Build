// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import XCTest
@testable import FocusLedgerCore

final class FocusLedgerCoreTests: XCTestCase {
    func testTimerStateMachineLifecycleAndGuards() throws {
        let project = FocusProject(
            id: "proj-1",
            name: "API Refactor",
            clientName: "Acme Corp",
            hourlyRateCents: 15000,
            currencyCode: "USD"
        )

        let t0 = Date(timeIntervalSince1970: 1_700_000_000)

        // Guard: empty task title rejected
        XCTAssertThrowsError(
            try FocusTimerEngine.start(
                state: .idle,
                projectId: project.id,
                taskTitle: "   ",
                now: t0
            )
        )

        // Start 50-minute deep work block
        let running = try FocusTimerEngine.start(
            state: .idle,
            projectId: project.id,
            taskTitle: "Implement auth middleware",
            notes: "JWT verification",
            blockType: .deepWork,
            targetDurationSeconds: 3000,
            billable: true,
            tags: ["backend", "security"],
            now: t0
        )
        XCTAssertEqual(running.phase, .running)

        // Guard: cannot start a second timer while running
        XCTAssertThrowsError(
            try FocusTimerEngine.start(
                state: running,
                projectId: project.id,
                taskTitle: "Another task",
                now: t0.addingTimeInterval(10)
            )
        )

        // Advance 20 minutes (1200s) and pause
        let t1 = t0.addingTimeInterval(1200)
        XCTAssertEqual(FocusTimerEngine.elapsedActiveSeconds(for: running, at: t1), 1200)
        XCTAssertEqual(FocusTimerEngine.remainingTargetSeconds(for: running, at: t1), 1800)
        let paused = try FocusTimerEngine.pause(state: running, now: t1)
        XCTAssertEqual(paused.phase, .paused)

        // Wait 5 minutes (300s) while paused, then resume
        let t2 = t1.addingTimeInterval(300)
        XCTAssertEqual(FocusTimerEngine.elapsedActiveSeconds(for: paused, at: t2), 1200)
        XCTAssertEqual(FocusTimerEngine.elapsedPausedSeconds(for: paused, at: t2), 300)
        let resumed = try FocusTimerEngine.resume(state: paused, now: t2)
        XCTAssertEqual(resumed.phase, .running)

        // Run another 35 minutes (2100s) -> total active 3300s (55m, 5m over 50m target)
        let t3 = t2.addingTimeInterval(2100)
        XCTAssertTrue(FocusTimerEngine.isOverTarget(for: resumed, at: t3))
        XCTAssertEqual(FocusTimerEngine.remainingTargetSeconds(for: resumed, at: t3), -300)

        let finalized = try FocusTimerEngine.stopAndFinalize(state: resumed, project: project, now: t3)
        XCTAssertEqual(finalized.nextState, .idle)
        XCTAssertEqual(finalized.entry.activeSeconds, 3300)
        XCTAssertEqual(finalized.entry.pausedSeconds, 300)
        XCTAssertEqual(finalized.entry.clientName, "Acme Corp")
        XCTAssertEqual(finalized.entry.tags, ["backend", "security"])
    }

    func testRoundingAndBillableRollupsByClientAndProject() {
        let base = Date(timeIntervalSince1970: 1_700_100_000)

        // Entry 1: 31 minutes (1860s) @ $120/h -> under 15m rounding = 45m (0.75h) = $90.00
        let e1 = FocusSessionEntry(
            projectId: "p-acme-ios",
            projectName: "iOS Client",
            clientName: "Acme Corp",
            taskTitle: "Offline sync queue",
            startedAt: base,
            endedAt: base.addingTimeInterval(1860),
            activeSeconds: 1860,
            hourlyRateCents: 12000,
            currencyCode: "USD",
            billable: true
        )

        // Entry 2: 60 minutes (3600s) @ $120/h -> 1.00h = $120.00
        let e2 = FocusSessionEntry(
            projectId: "p-acme-ios",
            projectName: "iOS Client",
            clientName: "Acme Corp",
            taskTitle: "Keychain migration",
            startedAt: base.addingTimeInterval(4000),
            endedAt: base.addingTimeInterval(7600),
            activeSeconds: 3600,
            hourlyRateCents: 12000,
            currencyCode: "USD",
            billable: true
        )

        // Entry 3: Non-billable internal admin (1800s) -> $0.00 billed
        let e3 = FocusSessionEntry(
            projectId: "p-internal",
            projectName: "Bookkeeping",
            clientName: "Internal",
            taskTitle: "Quarterly receipts",
            startedAt: base.addingTimeInterval(8000),
            endedAt: base.addingTimeInterval(9800),
            activeSeconds: 1800,
            hourlyRateCents: 10000,
            currencyCode: "USD",
            billable: false
        )

        // Verify rounding boundary directly
        XCTAssertEqual(RoundingIncrement.fifteenMinutes.roundSeconds(1860), 2700)
        XCTAssertEqual(RoundingIncrement.sixMinutes.roundSeconds(361), 720)
        XCTAssertEqual(RoundingIncrement.none.roundSeconds(1860), 1860)

        let summary = FocusLedgerAnalytics.summarize(entries: [e1, e2, e3], rounding: .fifteenMinutes)
        XCTAssertEqual(summary.totalSessions, 3)
        XCTAssertEqual(summary.billableSessions, 2)
        XCTAssertEqual(summary.totalActiveSeconds, 7260)
        XCTAssertEqual(summary.totalBillableSeconds, 6300) // 2700 + 3600
        XCTAssertEqual(summary.totalBillableHours, 1.75, accuracy: 1e-6)
        XCTAssertEqual(summary.totalBillableAmountCents, 21000) // $90 + $120 = $210.00

        XCTAssertEqual(summary.byClient.count, 2)
        XCTAssertEqual(summary.byClient.first?.clientName, "Acme Corp")
        XCTAssertEqual(summary.byClient.first?.totalAmountCents, 21000)
        XCTAssertEqual(FocusLedgerAnalytics.formatCurrency(cents: 21000, currencyCode: "USD"), "$210.00")
    }

    func testCSVAndMarkdownClientTimesheetExports() {
        let base = Date(timeIntervalSince1970: 1_700_200_000)
        let entry = FocusSessionEntry(
            projectId: "p-beta",
            projectName: "Design System",
            clientName: "Northstar Labs",
            taskTitle: "=SUM(A1:A2) Audit | Tokens",
            notes: "Delivered \"final\" tokens",
            blockType: .clientSession,
            startedAt: base,
            endedAt: base.addingTimeInterval(5400),
            activeSeconds: 5400,
            hourlyRateCents: 16000,
            currencyCode: "USD",
            billable: true,
            tags: ["ui", "audit"]
        )

        let csv = FocusLedgerExporter.exportCSV(entries: [entry], rounding: .none, includeSummaryRow: true)
        XCTAssertTrue(csv.contains("date_utc,started_utc,ended_utc,client,project,task"))
        // Formula-injection neutralization on leading '='
        XCTAssertTrue(csv.contains("\"'=SUM(A1:A2) Audit | Tokens\""))
        // Escaped quotes inside notes
        XCTAssertTrue(csv.contains("\"Delivered \"\"final\"\" tokens\""))
        // 1.50 hours * $160.00 = $240.00
        XCTAssertTrue(csv.contains("\"1.50\",\"160.00\",\"240.00\""))
        XCTAssertTrue(csv.contains("\"TOTAL\""))

        let md = FocusLedgerExporter.exportMarkdown(
            entries: [entry],
            rounding: .none,
            title: "Northstar Timesheet",
            invoiceReference: "INV-2026-109"
        )
        XCTAssertTrue(md.contains("# Northstar Timesheet"))
        XCTAssertTrue(md.contains("**Invoice Reference:** INV-2026-109"))
        XCTAssertTrue(md.contains("| Northstar Labs | 1 | 1.50 | $240.00 |"))
        // Pipe characters inside task title escaped to '/'
        XCTAssertTrue(md.contains("Audit / Tokens"))
    }

    func testOfflineRepositoryPersistsActiveTimerAcrossReload() throws {
        let tmpFile = FileManager.default.temporaryDirectory
            .appendingPathComponent("FocusLedgerRepo-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: tmpFile) }

        let repo = FocusLedgerRepository(fileURL: tmpFile)
        let t0 = Date(timeIntervalSince1970: 1_700_300_000)

        let active = try FocusTimerEngine.start(
            state: .idle,
            projectId: "proj-client-retainer",
            taskTitle: "Offline crash recovery test",
            targetDurationSeconds: 1500,
            now: t0
        )

        var snapshot = repo.load()
        snapshot.activeTimer = active
        snapshot.rounding = .fifteenMinutes
        try repo.save(snapshot)

        // Simulate cold app relaunch 10 minutes later
        let reloaded = repo.load()
        XCTAssertEqual(reloaded.activeTimer.phase, .running)
        XCTAssertEqual(reloaded.activeTimer.taskTitle, "Offline crash recovery test")
        XCTAssertEqual(reloaded.rounding, .fifteenMinutes)
        XCTAssertEqual(
            FocusTimerEngine.elapsedActiveSeconds(for: reloaded.activeTimer, at: t0.addingTimeInterval(600)),
            600
        )
    }
}
