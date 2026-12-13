// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import PromptVaultCore

struct PromptDiffTabView: View {
    @Bindable var store: PromptVaultAppStore
    @State private var selectedRevisionID: String = ""
    @State private var customBaselineText: String = ""
    @State private var useCustomBaseline: Bool = false

    var body: some View {
        let active = store.activeRecord
        let revisions = active?.revisions ?? []
        let chosenRevision = revisions.first(where: { $0.id == selectedRevisionID }) ?? revisions.first

        let originalText: String = {
            if useCustomBaseline {
                return customBaselineText
            }
            if let rev = chosenRevision {
                return rev.systemPrompt + "\n---\n" + rev.userTemplate
            }
            return active?.systemPrompt ?? ""
        }()

        let revisedText: String = {
            guard let active else { return "" }
            return active.systemPrompt + "\n---\n" + active.userTemplate
        }()

        let report = PromptDiffEngine.diff(original: originalText, revised: revisedText)

        NavigationStack {
            List {
                Section("Diff Source") {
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

                    Toggle("Compare Against Custom Baseline", isOn: $useCustomBaseline)

                    if useCustomBaseline {
                        TextEditor(text: $customBaselineText)
                            .font(.caption.monospaced())
                            .frame(minHeight: 80)
                    } else if !revisions.isEmpty {
                        Picker("Baseline Revision", selection: Binding(
                            get: { chosenRevision?.id ?? "" },
                            set: { selectedRevisionID = $0 }
                        )) {
                            ForEach(revisions) { rev in
                                Text(rev.note).tag(rev.id)
                            }
                        }
                    } else {
                        Text("No saved revisions yet — snapshot a revision in the Vault tab or toggle Custom Baseline.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("Summary") {
                    HStack(spacing: 16) {
                        Label("+\(report.addedCount)", systemImage: "plus.circle.fill")
                            .foregroundStyle(PromptTheme.green)
                        Label("-\(report.removedCount)", systemImage: "minus.circle.fill")
                            .foregroundStyle(.red)
                        Label("\(report.unchangedCount) unchanged", systemImage: "equal.circle")
                            .foregroundStyle(.secondary)
                    }
                    .font(.subheadline.monospaced())
                }

                Section("Unified Line Diff") {
                    ForEach(report.lines) { line in
                        HStack(alignment: .top, spacing: 8) {
                            Text(line.prefixSymbol)
                                .font(.caption.monospaced().bold())
                                .foregroundStyle(colorFor(line.kind))
                            Text(line.text.isEmpty ? " " : line.text)
                                .font(.caption.monospaced())
                                .foregroundStyle(line.kind == .unchanged ? .secondary : .primary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .padding(.vertical, 2)
                        .listRowBackground(backgroundFor(line.kind))
                    }
                }

                Section("Token & Input Cost Delta (Per 1M Scale)") {
                    ForEach(report.modelDeltas.prefix(5)) { delta in
                        HStack {
                            Text(delta.model.displayName)
                                .font(.subheadline)
                            Spacer()
                            let sign = delta.tokenDelta >= 0 ? "+" : ""
                            Text("\(sign)\(delta.tokenDelta) tok")
                                .font(.caption.monospaced())
                                .foregroundStyle(delta.tokenDelta <= 0 ? PromptTheme.green : PromptTheme.amber)
                        }
                    }
                }
            }
            .navigationTitle("Prompt Diff")
        }
    }

    private func colorFor(_ kind: DiffKind) -> Color {
        switch kind {
        case .added: return PromptTheme.green
        case .removed: return .red
        case .unchanged: return .secondary
        }
    }

    private func backgroundFor(_ kind: DiffKind) -> Color {
        switch kind {
        case .added: return PromptTheme.green.opacity(0.12)
        case .removed: return Color.red.opacity(0.12)
        case .unchanged: return Color.clear
        }
    }
}
#endif
