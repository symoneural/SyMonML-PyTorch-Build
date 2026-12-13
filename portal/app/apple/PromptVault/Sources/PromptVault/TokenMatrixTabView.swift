// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import PromptVaultCore

struct TokenMatrixTabView: View {
    @Bindable var store: PromptVaultAppStore
    @State private var selectedProviderFilter: String = "All"

    private let filters = ["All", "Symon", "Anthropic", "OpenAI", "Google"]

    var body: some View {
        let active = store.activeRecord
        let sysText = active?.renderedSystem() ?? ""
        let usrText = active?.renderedUser() ?? ""
        let allEstimates = TokenCostEngine.costMatrix(
            systemPrompt: sysText,
            userPrompt: usrText,
            expectedOutputTokens: store.expectedOutputTokens,
            batchRuns: store.batchRuns
        )
        let filtered = allEstimates.filter { row in
            selectedProviderFilter == "All" || row.model.provider.rawValue == selectedProviderFilter
        }
        let maxFrontierBatch = allEstimates.map(\.batchTotalCostUSD).max() ?? 0

        NavigationStack {
            List {
                Section("Active Prompt & Workload Budget") {
                    if let active {
                        Picker("Prompt", selection: Binding(
                            get: { store.selectedRecordID ?? active.id },
                            set: { store.selectedRecordID = $0 }
                        )) {
                            ForEach(store.records) { rec in
                                Text(rec.title).tag(rec.id)
                            }
                        }
                    }

                    Stepper("Expected Output: \(store.expectedOutputTokens) tok", value: $store.expectedOutputTokens, in: 64...8192, step: 64)
                    Stepper("Batch Runs: \(store.batchRuns)x", value: $store.batchRuns, in: 1...10000, step: 50)

                    Picker("Provider", selection: $selectedProviderFilter) {
                        ForEach(filters, id: \.self) { Text($0).tag($0) }
                    }
                    .pickerStyle(.segmented)
                }

                Section("Strict-Local Savings") {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Symon 27B Strict-Local")
                                .font(.subheadline.weight(.semibold))
                            Text("Saves up to \(TokenCostEngine.formatUSD(maxFrontierBatch)) per \(store.batchRuns)x batch vs peak frontier API")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text("$0.00")
                            .font(.headline.monospaced())
                            .foregroundStyle(PromptTheme.green)
                    }
                }

                Section("Offline Token & Cost Matrix (\(filtered.count) Models)") {
                    ForEach(filtered) { row in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(row.model.displayName)
                                    .font(.headline)
                                Spacer()
                                Text(TokenCostEngine.formatUSD(row.batchTotalCostUSD))
                                    .font(.headline.monospaced())
                                    .foregroundStyle(row.model.isStrictLocal ? PromptTheme.green : PromptTheme.amber)
                            }

                            HStack {
                                Text("In: \(row.inputTokens) • Out: \(row.expectedOutputTokens) • Total: \(row.totalTokens)")
                                Spacer()
                                Text("1x: \(TokenCostEngine.formatUSD(row.totalRunCostUSD))")
                            }
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)

                            ProgressView(value: min(1.0, row.contextUtilization))
                                .tint(row.exceedsContextWindow ? .red : (row.model.isStrictLocal ? PromptTheme.green : PromptTheme.amber))

                            HStack {
                                Text("Context: \(String(format: "%.2f%%", row.contextUtilization * 100.0)) of \(row.model.contextWindowTokens / 1024)K")
                                Spacer()
                                Text(row.model.tokenizer.rawValue)
                            }
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }

                Section("Export Matrix") {
                    let md = TokenCostEngine.exportMatrixMarkdown(filtered)
                    ShareLink(item: md, subject: Text("PromptVault Offline Cost Matrix")) {
                        Label("Share Markdown Cost Table", systemImage: "square.and.arrow.up")
                    }
                }
            }
            .navigationTitle("Token & Cost Matrix")
        }
    }
}
#endif
