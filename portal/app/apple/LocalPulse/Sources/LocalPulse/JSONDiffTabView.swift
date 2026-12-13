// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import LocalPulseCore

struct JSONDiffTabView: View {
    @Bindable var store: LocalPulseStore
    @State private var baselineJSON = """
    {
      "status": "ok",
      "gpu": { "temp_c": 58, "vram_used_mb": 9120 },
      "models": ["qwen3-14b", "nomic-embed"]
    }
    """
    @State private var candidateJSON = """
    {
      "status": "ok",
      "gpu": { "temp_c": 67, "vram_used_mb": 12480 },
      "models": ["qwen3-14b", "qwen4-35b-q4"],
      "queue_depth": 2
    }
    """
    @State private var snapshotLabel = "Health Snapshot"
    @State private var report: JSONDiffReport?
    @State private var diffError: String?

    var body: some View {
        NavigationStack {
            List {
                Section("Baseline JSON") {
                    TextEditor(text: $baselineJSON)
                        .font(.caption.monospaced())
                        .frame(minHeight: 100)
                        .accessibilityLabel("Baseline JSON payload")
                }

                Section("Candidate JSON") {
                    TextEditor(text: $candidateJSON)
                        .font(.caption.monospaced())
                        .frame(minHeight: 100)
                        .accessibilityLabel("Candidate JSON payload")
                }

                Section("Actions") {
                    Button {
                        runDiff()
                    } label: {
                        Label("Compute JSON Diff", systemImage: "arrow.left.arrow.right")
                    }
                    HStack {
                        TextField("Snapshot Label", text: $snapshotLabel)
                        Button("Save") {
                            store.saveSnapshot(
                                targetID: store.targets.first?.id ?? "manual",
                                label: snapshotLabel.isEmpty ? "Snapshot" : snapshotLabel,
                                rawJSON: candidateJSON
                            )
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }

                if let diffError {
                    Section("Parse Error") {
                        Text(diffError)
                            .font(.caption)
                            .foregroundStyle(PulseTheme.crimson)
                    }
                }

                if let report {
                    Section("Diff Results (+\(report.addedCount) / ~\(report.modifiedCount) / -\(report.removedCount))") {
                        if report.isIdentical {
                            Label("Payloads are semantically identical", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(PulseTheme.emerald)
                        } else {
                            ForEach(report.entries) { entry in
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack {
                                        Text(entry.path)
                                            .font(.caption.monospaced().bold())
                                        Spacer()
                                        Text(entry.kind.rawValue)
                                            .font(.caption2.weight(.semibold))
                                            .foregroundStyle(color(for: entry.kind))
                                    }
                                    if let before = entry.beforeValue {
                                        Text("- \(before)")
                                            .font(.caption2.monospaced())
                                            .foregroundStyle(PulseTheme.crimson)
                                    }
                                    if let after = entry.afterValue {
                                        Text("+ \(after)")
                                            .font(.caption2.monospaced())
                                            .foregroundStyle(PulseTheme.emerald)
                                    }
                                }
                                .padding(.vertical, 2)
                            }
                        }

                        ShareLink(item: report.markdownSummary, subject: Text("LocalPulse JSON Diff")) {
                            Label("Share Diff Markdown", systemImage: "square.and.arrow.up")
                        }
                    }
                }

                if !store.snapshots.isEmpty {
                    Section("Saved Snapshots (\(store.snapshots.count))") {
                        ForEach(store.snapshots) { snap in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(snap.label).font(.subheadline.bold())
                                    Spacer()
                                    Text(snap.canonicalHash.prefix(8))
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                HStack {
                                    Button("Load Baseline") {
                                        baselineJSON = snap.rawJSON
                                        runDiff()
                                    }
                                    .buttonStyle(.bordered)
                                    .controlSize(.mini)
                                    Button("Load Candidate") {
                                        candidateJSON = snap.rawJSON
                                        runDiff()
                                    }
                                    .buttonStyle(.bordered)
                                    .controlSize(.mini)
                                }
                            }
                        }
                        .onDelete { offsets in
                            for idx in offsets {
                                store.deleteSnapshot(id: store.snapshots[idx].id)
                            }
                        }
                    }
                }
            }
            .navigationTitle("JSON Diff")
            .onAppear {
                if report == nil { runDiff() }
            }
        }
    }

    private func runDiff() {
        do {
            report = try JSONDiffEngine.diff(baselineJSON: baselineJSON, candidateJSON: candidateJSON)
            diffError = nil
        } catch {
            report = nil
            diffError = error.localizedDescription
        }
    }

    private func color(for kind: JSONDiffChangeKind) -> Color {
        switch kind {
        case .added: return PulseTheme.emerald
        case .modified: return PulseTheme.amber
        case .removed: return PulseTheme.crimson
        }
    }
}
#endif
