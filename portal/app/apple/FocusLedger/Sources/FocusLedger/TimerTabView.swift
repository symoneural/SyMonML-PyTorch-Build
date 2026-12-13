// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import FocusLedgerCore

struct TimerTabView: View {
    @Bindable var vm: FocusLedgerViewModel

    @State private var selectedProjectId: String = ""
    @State private var taskTitle: String = ""
    @State private var notes: String = ""
    @State private var tagsCSV: String = ""
    @State private var blockType: FocusBlockType = .deepWork
    @State private var targetMinutes: Int? = 50
    @State private var billable: Bool = true

    private let presets: [(String, Int?)] = [
        ("25m", 25),
        ("50m", 50),
        ("90m", 90),
        ("Open", nil),
    ]

    private var currentProject: FocusProject? {
        vm.project(for: selectedProjectId) ?? vm.activeProjects.first ?? vm.projects.first
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Active Focus Block") {
                    TimelineView(.periodic(from: .now, by: 1.0)) { context in
                        let now = context.date
                        let activeSecs = FocusTimerEngine.elapsedActiveSeconds(for: vm.activeTimer, at: now)
                        let pausedSecs = FocusTimerEngine.elapsedPausedSeconds(for: vm.activeTimer, at: now)
                        let remaining = FocusTimerEngine.remainingTargetSeconds(for: vm.activeTimer, at: now)
                        let overTarget = FocusTimerEngine.isOverTarget(for: vm.activeTimer, at: now)

                        VStack(spacing: 12) {
                            Text(FocusTimerEngine.formatClock(activeSecs))
                                .font(.system(size: 46, weight: .bold, design: .monospaced))
                                .foregroundStyle(vm.activeTimer.phase == .running ? FocusTheme.accent : .primary)
                                .frame(maxWidth: .infinity)
                                .accessibilityLabel("Elapsed time \(FocusTimerEngine.formatCompactDuration(activeSecs))")

                            HStack(spacing: 16) {
                                Label(phaseLabel, systemImage: phaseIcon)
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(vm.activeTimer.phase == .running ? FocusTheme.green : .secondary)

                                if let remaining {
                                    Text(overTarget ? "Over by \(FocusTimerEngine.formatClock(abs(remaining)))" : "Remaining \(FocusTimerEngine.formatClock(remaining))")
                                        .font(.caption.monospaced())
                                        .foregroundStyle(overTarget ? .orange : .secondary)
                                }

                                if pausedSecs > 0 {
                                    Text("Paused \(FocusTimerEngine.formatCompactDuration(pausedSecs))")
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                            }

                            if vm.activeTimer.phase != .idle {
                                Text(vm.activeTimer.taskTitle)
                                    .font(.headline)
                                    .multilineTextAlignment(.center)
                            }
                        }
                        .padding(.vertical, 8)
                    }

                    timerActionRow
                }

                if vm.activeTimer.phase == .idle {
                    Section("Configure Next Block") {
                        if !vm.activeProjects.isEmpty {
                            Picker("Project", selection: $selectedProjectId) {
                                ForEach(vm.activeProjects) { proj in
                                    Text("\(proj.name) · \(proj.clientName)").tag(proj.id)
                                }
                            }
                            .onChange(of: selectedProjectId) { _, nextId in
                                if let proj = vm.project(for: nextId) {
                                    billable = proj.defaultBillable
                                }
                            }
                        }

                        TextField("Task or deliverable label", text: $taskTitle)
                            .accessibilityLabel("Task or deliverable label")

                        Picker("Block Type", selection: $blockType) {
                            ForEach(FocusBlockType.allCases) { kind in
                                Text(kind.rawValue).tag(kind)
                            }
                        }

                        HStack {
                            Text("Target")
                            Spacer()
                            ForEach(presets, id: \.0) { label, mins in
                                Button(label) {
                                    targetMinutes = mins
                                }
                                .buttonStyle(.bordered)
                                .tint(targetMinutes == mins ? FocusTheme.accent : .secondary)
                                .accessibilityLabel("Target duration \(label)")
                            }
                        }

                        Toggle("Billable Time", isOn: $billable)

                        TextField("Tags (comma separated)", text: $tagsCSV)
                        TextField("Session notes (optional)", text: $notes)
                    }
                }

                if let status = vm.statusMessage {
                    Section {
                        Text(status)
                            .font(.footnote)
                            .foregroundStyle(FocusTheme.green)
                    }
                }

                if let err = vm.errorMessage {
                    Section {
                        Text(err)
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }

                Section("Ledger Snapshot") {
                    let summary = FocusLedgerAnalytics.summarize(entries: vm.entries, rounding: vm.rounding)
                    LabeledContent("Logged Blocks", value: "\(summary.totalSessions)")
                    LabeledContent("Billable Hours", value: String(format: "%.2f h", summary.totalBillableHours))
                    LabeledContent(
                        "Total Billable",
                        value: FocusLedgerAnalytics.formatCurrency(
                            cents: summary.totalBillableAmountCents,
                            currencyCode: summary.primaryCurrencyCode
                        )
                    )
                }
            }
            .navigationTitle("FocusLedger")
            .onAppear {
                if selectedProjectId.isEmpty, let first = vm.activeProjects.first ?? vm.projects.first {
                    selectedProjectId = first.id
                    billable = first.defaultBillable
                }
            }
        }
    }

    private var phaseLabel: String {
        switch vm.activeTimer.phase {
        case .idle: return "Idle"
        case .running: return "Running (Persisted Offline)"
        case .paused: return "Paused"
        }
    }

    private var phaseIcon: String {
        switch vm.activeTimer.phase {
        case .idle: return "circle"
        case .running: return "record.circle.fill"
        case .paused: return "pause.circle.fill"
        }
    }

    @ViewBuilder
    private var timerActionRow: some View {
        switch vm.activeTimer.phase {
        case .idle:
            Button {
                let projId = currentProject?.id ?? ""
                vm.startTimer(
                    projectId: projId,
                    taskTitle: taskTitle.isEmpty ? "\(blockType.rawValue) Block" : taskTitle,
                    notes: notes,
                    blockType: blockType,
                    targetMinutes: targetMinutes,
                    billable: billable,
                    tagsCSV: tagsCSV
                )
            } label: {
                Label("Start Focus Block", systemImage: "play.fill")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .tint(FocusTheme.accent)
            .accessibilityLabel("Start Focus Block")

        case .running:
            HStack(spacing: 12) {
                Button {
                    vm.pauseTimer()
                } label: {
                    Label("Pause", systemImage: "pause.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)

                Button {
                    vm.stopAndLogTimer()
                    taskTitle = ""
                    notes = ""
                } label: {
                    Label("Stop & Log", systemImage: "checkmark.circle.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(FocusTheme.green)
            }

        case .paused:
            VStack(spacing: 10) {
                HStack(spacing: 12) {
                    Button {
                        vm.resumeTimer()
                    } label: {
                        Label("Resume", systemImage: "play.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(FocusTheme.accent)

                    Button {
                        vm.stopAndLogTimer()
                        taskTitle = ""
                        notes = ""
                    } label: {
                        Label("Stop & Log", systemImage: "checkmark.circle.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(FocusTheme.green)
                }

                Button(role: .destructive) {
                    vm.discardTimer()
                } label: {
                    Label("Discard Block", systemImage: "trash")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
        }
    }
}
#endif
