// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import FocusLedgerCore

struct ProjectsSettingsTabView: View {
    @Bindable var vm: FocusLedgerViewModel
    @State private var showNewProjectSheet: Bool = false

    var body: some View {
        NavigationStack {
            List {
                Section("Clients & Hourly Rates") {
                    ForEach(vm.projects) { proj in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(proj.name)
                                    .font(.headline)
                                    .strikethrough(proj.isArchived)
                                Text("\(proj.clientName) · \(proj.defaultBillable ? "Billable" : "Non-billable")")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Text("\(FocusLedgerAnalytics.formatCurrency(cents: proj.hourlyRateCents, currencyCode: proj.currencyCode))/h")
                                .font(.subheadline.monospaced().weight(.semibold))
                                .foregroundStyle(proj.isArchived ? .secondary : FocusTheme.accent)
                        }
                        .swipeActions {
                            Button {
                                vm.toggleArchiveProject(id: proj.id)
                            } label: {
                                Label(proj.isArchived ? "Unarchive" : "Archive", systemImage: proj.isArchived ? "tray.and.arrow.up" : "archivebox")
                            }
                            .tint(.orange)
                        }
                    }
                }

                Section("Appearance & Privacy") {
                    Toggle("Dark Mode", isOn: $vm.darkMode)
                    LabeledContent("Storage Mode", value: "100% On-Device JSON")
                    LabeledContent("Telemetry & Subscriptions", value: "None ($4.99 One-Time)")
                }
            }
            .navigationTitle("Projects & Settings")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        showNewProjectSheet = true
                    } label: {
                        Label("New Project", systemImage: "plus")
                    }
                }
            }
            .sheet(isPresented: $showNewProjectSheet) {
                NewProjectSheet(vm: vm)
            }
        }
    }
}

private struct NewProjectSheet: View {
    @Bindable var vm: FocusLedgerViewModel
    @Environment(\.dismiss) private var dismiss

    @State private var name: String = ""
    @State private var clientName: String = ""
    @State private var rateText: String = "150"
    @State private var currencyCode: String = "USD"
    @State private var defaultBillable: Bool = true

    var body: some View {
        NavigationStack {
            Form {
                TextField("Project Name", text: $name)
                TextField("Client Name", text: $clientName)
                TextField("Hourly Rate", text: $rateText)
                    #if os(iOS)
                    .keyboardType(.decimalPad)
                    #endif
                TextField("Currency Code (USD, EUR, GBP)", text: $currencyCode)
                Toggle("Billable by Default", isOn: $defaultBillable)
            }
            .navigationTitle("New Project")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add") {
                        let rate = Double(rateText.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0.0
                        vm.addProject(
                            name: name,
                            clientName: clientName,
                            hourlyRateDollars: rate,
                            currencyCode: currencyCode,
                            defaultBillable: defaultBillable
                        )
                        dismiss()
                    }
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }
}
#endif
