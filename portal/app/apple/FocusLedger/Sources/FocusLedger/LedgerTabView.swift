// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import FocusLedgerCore

struct LedgerTabView: View {
    @Bindable var vm: FocusLedgerViewModel

    @State private var billableOnly: Bool = false
    @State private var selectedClient: String = "All"
    @State private var showManualSheet: Bool = false

    private var filteredEntries: [FocusSessionEntry] {
        vm.entries.filter { entry in
            if billableOnly && !entry.billable { return false }
            if selectedClient != "All" && entry.clientName != selectedClient { return false }
            return true
        }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Filters") {
                    Toggle("Billable Entries Only", isOn: $billableOnly)
                    Picker("Client", selection: $selectedClient) {
                        Text("All Clients").tag("All")
                        ForEach(vm.uniqueClients, id: \.self) { client in
                            Text(client).tag(client)
                        }
                    }
                }

                Section("Logged Sessions (\(filteredEntries.count))") {
                    if filteredEntries.isEmpty {
                        ContentUnavailableView(
                            "No Time Blocks Logged",
                            systemImage: "clock.badge.questionmark",
                            description: Text("Start a focus block on the Timer tab or log a manual entry.")
                        )
                    } else {
                        ForEach(filteredEntries) { entry in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(entry.taskTitle)
                                        .font(.headline)
                                    Spacer()
                                    Text(
                                        entry.billable
                                            ? FocusLedgerAnalytics.formatCurrency(
                                                cents: entry.amountCents(rounding: vm.rounding),
                                                currencyCode: entry.currencyCode
                                            )
                                            : "Non-billable"
                                    )
                                    .font(.subheadline.monospaced().weight(.semibold))
                                    .foregroundStyle(entry.billable ? FocusTheme.green : .secondary)
                                }

                                HStack {
                                    Text("\(entry.clientName) · \(entry.projectName)")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    Spacer()
                                    Text(
                                        "\(FocusTimerEngine.formatCompactDuration(entry.activeSeconds)) (\(String(format: "%.2fh", entry.billableHours(rounding: vm.rounding))))"
                                    )
                                    .font(.caption.monospaced())
                                    .foregroundStyle(.secondary)
                                }

                                if !entry.notes.isEmpty {
                                    Text(entry.notes)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .padding(.vertical, 2)
                            .swipeActions(edge: .leading) {
                                Button {
                                    vm.toggleBillable(entryId: entry.id)
                                } label: {
                                    Label(entry.billable ? "Mark Non-billable" : "Mark Billable", systemImage: "dollarsign.circle")
                                }
                                .tint(FocusTheme.accent)
                            }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) {
                                    vm.deleteEntry(id: entry.id)
                                } label: {
                                    Label("Delete", systemImage: "trash")
                                }
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
            .navigationTitle("Time Ledger")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        showManualSheet = true
                    } label: {
                        Label("Add Manual Entry", systemImage: "plus")
                    }
                }
            }
            .sheet(isPresented: $showManualSheet) {
                ManualEntrySheet(vm: vm)
            }
        }
    }
}

private struct ManualEntrySheet: View {
    @Bindable var vm: FocusLedgerViewModel
    @Environment(\.dismiss) private var dismiss

    @State private var projectId: String = ""
    @State private var taskTitle: String = ""
    @State private var notes: String = ""
    @State private var minutesText: String = "60"
    @State private var blockType: FocusBlockType = .clientSession
    @State private var billable: Bool = true

    var body: some View {
        NavigationStack {
            Form {
                Picker("Project", selection: $projectId) {
                    ForEach(vm.activeProjects) { proj in
                        Text("\(proj.name) · \(proj.clientName)").tag(proj.id)
                    }
                }
                TextField("Task description", text: $taskTitle)
                TextField("Duration (minutes)", text: $minutesText)
                    #if os(iOS)
                    .keyboardType(.numberPad)
                    #endif
                Picker("Block Type", selection: $blockType) {
                    ForEach(FocusBlockType.allCases) { kind in
                        Text(kind.rawValue).tag(kind)
                    }
                }
                Toggle("Billable", isOn: $billable)
                TextField("Notes (optional)", text: $notes)
            }
            .navigationTitle("Manual Time Entry")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        let proj = vm.project(for: projectId) ?? vm.activeProjects.first ?? vm.projects.first
                        if let proj {
                            let mins = Int(minutesText.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 30
                            vm.addManualEntry(
                                project: proj,
                                taskTitle: taskTitle.isEmpty ? "Logged Session" : taskTitle,
                                notes: notes,
                                blockType: blockType,
                                minutes: mins,
                                billable: billable
                            )
                        }
                        dismiss()
                    }
                }
            }
            .onAppear {
                if projectId.isEmpty, let first = vm.activeProjects.first ?? vm.projects.first {
                    projectId = first.id
                    billable = first.defaultBillable
                }
            }
        }
    }
}
#endif
