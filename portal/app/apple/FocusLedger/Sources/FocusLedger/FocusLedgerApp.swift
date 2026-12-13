// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import Observation
import SwiftUI
import FocusLedgerCore
import SymonKit

enum FocusTheme {
    static let accent = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)
    static let green = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    static let fgSecondary = Color(red: SymonPalette.fgSecondaryRGB.red, green: SymonPalette.fgSecondaryRGB.green, blue: SymonPalette.fgSecondaryRGB.blue)
}

@MainActor
@Observable
public final class FocusLedgerViewModel {
    private let repository: FocusLedgerRepository

    public var projects: [FocusProject] = []
    public var entries: [FocusSessionEntry] = []
    public var activeTimer: ActiveTimerState = .idle
    public var rounding: RoundingIncrement = .sixMinutes
    public var defaultCurrencyCode: String = "USD"
    public var statusMessage: String?
    public var errorMessage: String?

    public var darkMode: Bool {
        didSet { UserDefaults.standard.set(darkMode, forKey: "focusledger_dark_mode") }
    }

    public init(repository: FocusLedgerRepository = FocusLedgerRepository()) {
        self.repository = repository
        if UserDefaults.standard.object(forKey: "focusledger_dark_mode") == nil {
            self.darkMode = true
        } else {
            self.darkMode = UserDefaults.standard.bool(forKey: "focusledger_dark_mode")
        }
        let snapshot = repository.load()
        self.projects = snapshot.projects.isEmpty ? FocusLedgerSnapshot.defaultProjects : snapshot.projects
        self.entries = snapshot.entries
        self.activeTimer = snapshot.activeTimer
        self.rounding = snapshot.rounding
        self.defaultCurrencyCode = snapshot.defaultCurrencyCode
    }

    public var activeProjects: [FocusProject] {
        projects.filter { !$0.isArchived }
    }

    public var uniqueClients: [String] {
        let names = Set(projects.map(\.clientName) + entries.map(\.clientName))
        return names.filter { !$0.isEmpty }.sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }
    }

    public func project(for id: String) -> FocusProject? {
        projects.first { $0.id == id }
    }

    public func startTimer(
        projectId: String,
        taskTitle: String,
        notes: String,
        blockType: FocusBlockType,
        targetMinutes: Int?,
        billable: Bool,
        tagsCSV: String
    ) {
        let tags = tagsCSV
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let targetSeconds = targetMinutes.map { $0 * 60 }
        do {
            activeTimer = try FocusTimerEngine.start(
                state: activeTimer,
                projectId: projectId,
                taskTitle: taskTitle,
                notes: notes,
                blockType: blockType,
                targetDurationSeconds: targetSeconds,
                billable: billable,
                tags: tags,
                now: Date()
            )
            errorMessage = nil
            statusMessage = "Started focus block: \(activeTimer.taskTitle)"
            persist()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func pauseTimer() {
        do {
            activeTimer = try FocusTimerEngine.pause(state: activeTimer, now: Date())
            errorMessage = nil
            statusMessage = "Timer paused"
            persist()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func resumeTimer() {
        do {
            activeTimer = try FocusTimerEngine.resume(state: activeTimer, now: Date())
            errorMessage = nil
            statusMessage = "Timer resumed"
            persist()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func stopAndLogTimer() {
        let selectedProject = project(for: activeTimer.projectId) ?? projects.first ?? FocusProject(
            name: "General",
            clientName: "Unassigned",
            hourlyRateCents: 10000,
            currencyCode: defaultCurrencyCode
        )
        do {
            let result = try FocusTimerEngine.stopAndFinalize(
                state: activeTimer,
                project: selectedProject,
                now: Date()
            )
            entries.insert(result.entry, at: 0)
            activeTimer = result.nextState
            errorMessage = nil
            statusMessage = "Logged \(FocusTimerEngine.formatCompactDuration(result.entry.activeSeconds)) to \(selectedProject.name)"
            persist()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func discardTimer() {
        activeTimer = FocusTimerEngine.discard()
        errorMessage = nil
        statusMessage = "Discarded active timer"
        persist()
    }

    public func addManualEntry(
        project: FocusProject,
        taskTitle: String,
        notes: String,
        blockType: FocusBlockType,
        minutes: Int,
        billable: Bool,
        endedAt: Date = Date()
    ) {
        let clampedMinutes = max(1, minutes)
        let seconds = clampedMinutes * 60
        let startedAt = endedAt.addingTimeInterval(TimeInterval(-seconds))
        let entry = FocusSessionEntry(
            projectId: project.id,
            projectName: project.name,
            clientName: project.clientName,
            taskTitle: taskTitle.trimmingCharacters(in: .whitespacesAndNewlines),
            notes: notes.trimmingCharacters(in: .whitespacesAndNewlines),
            blockType: blockType,
            startedAt: startedAt,
            endedAt: endedAt,
            activeSeconds: seconds,
            pausedSeconds: 0,
            hourlyRateCents: project.hourlyRateCents,
            currencyCode: project.currencyCode,
            billable: billable
        )
        entries.insert(entry, at: 0)
        statusMessage = "Logged manual block (\(clampedMinutes)m)"
        persist()
    }

    public func toggleBillable(entryId: String) {
        guard let idx = entries.firstIndex(where: { $0.id == entryId }) else { return }
        entries[idx].billable.toggle()
        persist()
    }

    public func deleteEntry(id: String) {
        entries.removeAll { $0.id == id }
        persist()
    }

    public func addProject(
        name: String,
        clientName: String,
        hourlyRateDollars: Double,
        currencyCode: String,
        defaultBillable: Bool
    ) {
        let cleanName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanClient = clientName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanName.isEmpty else {
            errorMessage = "Project name is required."
            return
        }
        let cents = max(0, Int((hourlyRateDollars * 100.0).rounded()))
        let project = FocusProject(
            name: cleanName,
            clientName: cleanClient.isEmpty ? "Independent" : cleanClient,
            hourlyRateCents: cents,
            currencyCode: currencyCode.isEmpty ? defaultCurrencyCode : currencyCode,
            defaultBillable: defaultBillable
        )
        projects.insert(project, at: 0)
        errorMessage = nil
        statusMessage = "Added project \(project.name)"
        persist()
    }

    public func toggleArchiveProject(id: String) {
        guard let idx = projects.firstIndex(where: { $0.id == id }) else { return }
        projects[idx].isArchived.toggle()
        persist()
    }

    public func updateRounding(_ next: RoundingIncrement) {
        rounding = next
        persist()
    }

    private func persist() {
        let snapshot = FocusLedgerSnapshot(
            projects: projects,
            entries: entries,
            activeTimer: activeTimer,
            rounding: rounding,
            defaultCurrencyCode: defaultCurrencyCode
        )
        do {
            try repository.save(snapshot)
        } catch {
            errorMessage = "Save error: \(error.localizedDescription)"
        }
    }
}

@main
struct FocusLedgerApp: App {
    @State private var vm = FocusLedgerViewModel()

    var body: some Scene {
        WindowGroup {
            TabView {
                TimerTabView(vm: vm)
                    .tabItem { Label("Timer", systemImage: "timer") }

                LedgerTabView(vm: vm)
                    .tabItem { Label("Ledger", systemImage: "list.bullet.rectangle") }

                RollupsExportTabView(vm: vm)
                    .tabItem { Label("Rollups", systemImage: "chart.bar.doc.horizontal") }

                ProjectsSettingsTabView(vm: vm)
                    .tabItem { Label("Projects", systemImage: "folder.badge.gearshape") }
            }
            .preferredColorScheme(vm.darkMode ? .dark : .light)
            .tint(FocusTheme.accent)
        }
    }
}
#endif
