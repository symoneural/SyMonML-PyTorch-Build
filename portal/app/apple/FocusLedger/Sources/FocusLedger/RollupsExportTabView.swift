// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import FocusLedgerCore

struct RollupsExportTabView: View {
    @Bindable var vm: FocusLedgerViewModel

    @State private var selectedClient: String = "All"
    @State private var invoiceReference: String = ""
    @State private var previewFormat: ExportFormat = .markdown

    enum ExportFormat: String, CaseIterable, Identifiable {
        case markdown = "Markdown"
        case csv = "CSV"
        var id: String { rawValue }
    }

    private var scopedEntries: [FocusSessionEntry] {
        if selectedClient == "All" {
            return vm.entries
        }
        return vm.entries.filter { $0.clientName == selectedClient }
    }

    private var summary: LedgerSummary {
        FocusLedgerAnalytics.summarize(
            entries: scopedEntries,
            rounding: vm.rounding
        )
    }

    private var csvOutput: String {
        FocusLedgerExporter.exportCSV(entries: scopedEntries, rounding: vm.rounding)
    }

    private var markdownOutput: String {
        let title = selectedClient == "All"
            ? "FocusLedger Client Timesheet"
            : "FocusLedger Timesheet — \(selectedClient)"
        return FocusLedgerExporter.exportMarkdown(
            entries: scopedEntries,
            rounding: vm.rounding,
            title: title,
            invoiceReference: invoiceReference.isEmpty ? nil : invoiceReference
        )
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Billing Rules & Scope") {
                    Picker("Rounding", selection: Binding(
                        get: { vm.rounding },
                        set: { vm.updateRounding($0) }
                    )) {
                        ForEach(RoundingIncrement.allCases) { inc in
                            Text(inc.title).tag(inc)
                        }
                    }

                    Picker("Client Scope", selection: $selectedClient) {
                        Text("All Clients").tag("All")
                        ForEach(vm.uniqueClients, id: \.self) { client in
                            Text(client).tag(client)
                        }
                    }

                    TextField("Invoice Reference (optional, e.g. INV-2026-04)", text: $invoiceReference)
                }

                Section("Billable Rollup Summary") {
                    LabeledContent("Total Sessions", value: "\(summary.totalSessions) (\(summary.billableSessions) billable)")
                    LabeledContent("Raw Tracked Time", value: FocusTimerEngine.formatCompactDuration(summary.totalActiveSeconds))
                    LabeledContent("Billable Hours", value: String(format: "%.2f h", summary.totalBillableHours))
                    LabeledContent(
                        "Total Billable",
                        value: FocusLedgerAnalytics.formatCurrency(
                            cents: summary.totalBillableAmountCents,
                            currencyCode: summary.primaryCurrencyCode
                        )
                    )
                    .font(.headline)
                }

                if !summary.byClient.isEmpty {
                    Section("By Client") {
                        ForEach(summary.byClient) { client in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(client.clientName).font(.subheadline.weight(.semibold))
                                    Text("\(client.sessionCount) sessions · \(String(format: "%.2f h", client.billableHours))")
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Text(FocusLedgerAnalytics.formatCurrency(cents: client.totalAmountCents, currencyCode: client.currencyCode))
                                    .font(.body.monospaced().weight(.semibold))
                                    .foregroundStyle(FocusTheme.green)
                            }
                        }
                    }
                }

                if !summary.byProject.isEmpty {
                    Section("By Project") {
                        ForEach(summary.byProject) { proj in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(proj.projectName).font(.subheadline.weight(.semibold))
                                    Text("\(proj.clientName) · \(FocusLedgerAnalytics.formatCurrency(cents: proj.hourlyRateCents, currencyCode: proj.currencyCode))/h")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: 2) {
                                    Text(FocusLedgerAnalytics.formatCurrency(cents: proj.totalAmountCents, currencyCode: proj.currencyCode))
                                        .font(.subheadline.monospaced().weight(.semibold))
                                    Text(String(format: "%.2f h", proj.billableHours))
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }

                Section("Export Client Timesheet (100% Offline)") {
                    Picker("Preview Format", selection: $previewFormat) {
                        ForEach(ExportFormat.allCases) { fmt in
                            Text(fmt.rawValue).tag(fmt)
                        }
                    }
                    .pickerStyle(.segmented)

                    ShareLink(item: csvOutput, preview: SharePreview("FocusLedger Timesheet.csv")) {
                        Label("Share CSV Invoice Export", systemImage: "tablecells")
                    }

                    ShareLink(item: markdownOutput, preview: SharePreview("FocusLedger Timesheet.md")) {
                        Label("Share Markdown Client Timesheet", systemImage: "doc.plaintext")
                    }

                    Text(previewFormat == .csv ? csvOutput : markdownOutput)
                        .font(.caption2.monospaced())
                        .textSelection(.enabled)
                        .lineLimit(16)
                }
            }
            .navigationTitle("Rollups & Export")
        }
    }
}
#endif
