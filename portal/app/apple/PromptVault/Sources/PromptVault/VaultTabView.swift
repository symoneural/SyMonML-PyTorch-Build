// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import PromptVaultCore

struct VaultTabView: View {
    @Bindable var store: PromptVaultAppStore
    @State private var searchQuery = ""
    @State private var editingRecord: PromptRecord?

    private var filteredRecords: [PromptRecord] {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if q.isEmpty { return store.records }
        return store.records.filter {
            $0.title.lowercased().contains(q)
            || $0.category.lowercased().contains(q)
            || $0.systemPrompt.lowercased().contains(q)
            || $0.userTemplate.lowercased().contains(q)
        }
    }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack(spacing: 10) {
                        Image(systemName: store.strictLocalMode ? "lock.shield.fill" : "network")
                            .foregroundStyle(store.strictLocalMode ? PromptTheme.green : PromptTheme.amber)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(store.strictLocalMode ? "Strict-Local Air-Gap Active" : "SymonStack Eval Enabled")
                                .font(.subheadline.weight(.semibold))
                            Text("All prompts, variables, and diffs are stored 100% offline on device.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }

                Section("Parameterized Prompt Vault (\(filteredRecords.count))") {
                    ForEach(filteredRecords) { rec in
                        Button {
                            store.selectedRecordID = rec.id
                            editingRecord = rec
                        } label: {
                            PromptRowView(record: rec, isSelected: store.activeRecord?.id == rec.id)
                        }
                        .buttonStyle(.plain)
                        .swipeActions(edge: .trailing) {
                            Button(role: .destructive) {
                                store.deleteRecord(id: rec.id)
                            } label: {
                                Label("Delete", systemImage: "trash")
                            }
                        }
                    }
                }
            }
            .searchable(text: $searchQuery, prompt: "Search prompts or categories")
            .navigationTitle("PromptVault")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        let created = store.createNewPrompt()
                        editingRecord = created
                    } label: {
                        Label("New Prompt", systemImage: "plus")
                    }
                    .accessibilityLabel("Create new prompt template")
                }
            }
            .sheet(item: $editingRecord) { rec in
                PromptEditorSheet(store: store, initialRecord: rec)
            }
        }
    }
}

private struct PromptRowView: View {
    let record: PromptRecord
    let isSelected: Bool

    var body: some View {
        let rendered = record.renderedSystem() + "\n" + record.renderedUser()
        let symonTokens = TokenCostEngine.estimateTokens(for: rendered, family: .symonQwen)
        let leaks = SecretLeakScanner.scan(rendered)

        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(record.title)
                    .font(.headline)
                    .foregroundStyle(.primary)
                Spacer()
                if isSelected {
                    Text("ACTIVE")
                        .font(.caption2.weight(.bold))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(PromptTheme.amber.opacity(0.2))
                        .foregroundStyle(PromptTheme.amber)
                        .clipShape(Capsule())
                }
            }

            HStack(spacing: 10) {
                Label(record.category, systemImage: "tag")
                Label("\(symonTokens) tok", systemImage: "number")
                Label("\(record.variables.count) vars", systemImage: "curlybraces")
                if !leaks.isEmpty {
                    Label("\(leaks.count) leak", systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(PromptTheme.amber)
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        .padding(.vertical, 4)
    }
}

struct PromptEditorSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Bindable var store: PromptVaultAppStore

    @State private var draft: PromptRecord
    @State private var revisionNote = ""

    init(store: PromptVaultAppStore, initialRecord: PromptRecord) {
        self.store = store
        _draft = State(initialValue: initialRecord)
    }

    var body: some View {
        let vars = draft.variables
        let renderedSys = draft.renderedSystem()
        let renderedUsr = draft.renderedUser()
        let leaks = SecretLeakScanner.scan(renderedSys + "\n" + renderedUsr)
        let missing = PromptTemplateEngine.missingVariables(
            in: [draft.systemPrompt, draft.userTemplate],
            values: draft.variableDefaults
        )

        NavigationStack {
            Form {
                Section("Metadata") {
                    TextField("Prompt Title", text: $draft.title)
                    TextField("Category", text: $draft.category)
                }

                if !leaks.isEmpty {
                    Section("Secret & PII Leak Guard (\(leaks.count) Detected)") {
                        ForEach(leaks) { finding in
                            HStack {
                                Image(systemName: "exclamationmark.shield.fill")
                                    .foregroundStyle(PromptTheme.amber)
                                Text(finding.category)
                                Spacer()
                                Text(finding.preview)
                                    .font(.caption.monospaced())
                                    .foregroundStyle(.secondary)
                            }
                        }
                        Button("Redact All Sensitive Patterns") {
                            draft.systemPrompt = SecretLeakScanner.redact(draft.systemPrompt)
                            draft.userTemplate = SecretLeakScanner.redact(draft.userTemplate)
                            for key in draft.variableDefaults.keys {
                                if let val = draft.variableDefaults[key] {
                                    draft.variableDefaults[key] = SecretLeakScanner.redact(val)
                                }
                            }
                        }
                        .foregroundStyle(PromptTheme.amber)
                    }
                }

                Section("System Prompt Template") {
                    TextEditor(text: $draft.systemPrompt)
                        .font(.callout.monospaced())
                        .frame(minHeight: 90)
                }

                Section("User Prompt Template (use {{variable}})") {
                    TextEditor(text: $draft.userTemplate)
                        .font(.callout.monospaced())
                        .frame(minHeight: 110)
                }

                if !vars.isEmpty {
                    Section("Template Variables (\(vars.count))") {
                        ForEach(vars, id: \.self) { key in
                            let binding = Binding<String>(
                                get: { draft.variableDefaults[key] ?? "" },
                                set: { draft.variableDefaults[key] = $0 }
                            )
                            TextField("{{\(key)}}", text: binding)
                                .font(.body.monospaced())
                        }
                        if !missing.isEmpty {
                            Text("Unbound variables: \(missing.joined(separator: ", "))")
                                .font(.caption)
                                .foregroundStyle(PromptTheme.amber)
                        }
                    }
                }

                Section("Revision Snapshot") {
                    TextField("Revision note (e.g. tightened JSON schema)", text: $revisionNote)
                    Button("Save Snapshot to History (\(draft.revisions.count) saved)") {
                        store.saveRecord(draft)
                        store.snapshotRevision(for: draft.id, note: revisionNote)
                        if let updated = store.records.first(where: { $0.id == draft.id }) {
                            draft = updated
                        }
                        revisionNote = ""
                    }
                    .foregroundStyle(PromptTheme.green)
                }

                Section("Rendered Preview (Offline)") {
                    Text(renderedUsr)
                        .font(.caption.monospaced())
                        .textSelection(.enabled)
                }
            }
            .navigationTitle("Edit Prompt")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        store.saveRecord(draft)
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
        }
    }
}
#endif
