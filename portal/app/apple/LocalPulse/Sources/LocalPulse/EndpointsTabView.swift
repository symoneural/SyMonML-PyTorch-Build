// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import LocalPulseCore

struct EndpointsTabView: View {
    @Bindable var store: LocalPulseStore
    @State private var showingAddSheet = false
    @State private var newName = ""
    @State private var newURL = "http://192.168.1.10:8080/health"
    @State private var newExpectedStatus = "200"
    @State private var newWarnMs = "250"

    var body: some View {
        NavigationStack {
            List {
                if let status = store.statusMessage {
                    Section {
                        HStack(spacing: 8) {
                            Image(systemName: "bolt.horizontal.circle.fill")
                                .foregroundStyle(PulseTheme.emerald)
                            Text(status)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                Section("Watchlist (\(store.targets.count))") {
                    ForEach(store.targets) { target in
                        EndpointRowView(
                            target: target,
                            latest: store.latestSample(for: target.id),
                            stats: store.statistics(for: target.id),
                            onProbe: {
                                Task { await store.probeTarget(target) }
                            }
                        )
                    }
                    .onDelete { offsets in
                        for idx in offsets {
                            store.deleteTarget(id: store.targets[idx].id)
                        }
                    }
                }

                if !store.samples.isEmpty {
                    Section("Exports") {
                        ShareLink(
                            item: PulseWatchlistStore.exportCSV(targets: store.targets, samples: store.samples),
                            subject: Text("LocalPulse Probe CSV")
                        ) {
                            Label("Export Probe History (CSV)", systemImage: "tablecells")
                        }
                        ShareLink(
                            item: PulseWatchlistStore.exportMarkdown(targets: store.targets, samples: store.samples),
                            subject: Text("LocalPulse Probe Markdown")
                        ) {
                            Label("Export Probe Report (Markdown)", systemImage: "doc.plaintext")
                        }
                    }
                }
            }
            .navigationTitle("LocalPulse")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        Task { await store.probeAll() }
                    } label: {
                        if store.isProbing {
                            ProgressView()
                        } else {
                            Label("Probe All", systemImage: "play.fill")
                        }
                    }
                    .disabled(store.isProbing)
                    .accessibilityLabel("Probe all endpoints")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingAddSheet = true
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("Add endpoint")
                }
            }
            .sheet(isPresented: $showingAddSheet) {
                NavigationStack {
                    Form {
                        Section("Endpoint") {
                            TextField("Name (e.g. Local vLLM)", text: $newName)
                            TextField("URL (http:// or https://)", text: $newURL)
                                .keyboardType(.URL)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                        Section("Thresholds") {
                            TextField("Expected HTTP Status", text: $newExpectedStatus)
                                .keyboardType(.numberPad)
                            TextField("Warning Latency (ms)", text: $newWarnMs)
                                .keyboardType(.decimalPad)
                        }
                    }
                    .navigationTitle("Add Endpoint")
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Cancel") { showingAddSheet = false }
                        }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Save") {
                                let cleanName = newName.trimmingCharacters(in: .whitespacesAndNewlines)
                                let target = EndpointTarget(
                                    name: cleanName.isEmpty ? newURL : cleanName,
                                    urlString: newURL.trimmingCharacters(in: .whitespacesAndNewlines),
                                    expectedStatus: Int(newExpectedStatus) ?? 200,
                                    warningLatencyMs: Double(newWarnMs) ?? 250.0,
                                    tags: [EndpointProbeEngine.classifyHost(newURL).rawValue]
                                )
                                store.upsertTarget(target)
                                newName = ""
                                showingAddSheet = false
                            }
                            .disabled(newURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        }
                    }
                }
            }
        }
    }
}

private struct EndpointRowView: View {
    let target: EndpointTarget
    let latest: ProbeSample?
    let stats: LatencyStatistics
    let onProbe: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Circle()
                    .fill(latest.map { PulseTheme.healthColor($0.health) } ?? Color.secondary.opacity(0.4))
                    .frame(width: 10, height: 10)
                    .accessibilityHidden(true)
                Text(target.name)
                    .font(.headline)
                Spacer()
                Text(EndpointProbeEngine.classifyHost(target.urlString).rawValue)
                    .font(.caption2.weight(.semibold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(PulseTheme.sky.opacity(0.18), in: Capsule())
                    .foregroundStyle(PulseTheme.sky)
            }

            Text(target.urlString)
                .font(.caption.monospaced())
                .foregroundStyle(.secondary)
                .lineLimit(1)

            HStack(spacing: 12) {
                if let latest {
                    let statusText = latest.statusCode.map { "HTTP \($0)" } ?? "DOWN"
                    Text("\(statusText) · \(String(format: "%.0f ms", latest.latencyMs))")
                        .font(.caption.monospacedDigit().weight(.medium))
                        .foregroundStyle(PulseTheme.healthColor(latest.health))
                } else {
                    Text("Not probed yet")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                if stats.sampleCount > 1 {
                    Text("p50 \(String(format: "%.0f", stats.p50Ms))ms · p95 \(String(format: "%.0f", stats.p95Ms))ms · \(String(format: "%.0f%%", stats.uptimePercent))")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }

                Spacer()

                Button("Probe", action: onProbe)
                    .buttonStyle(.bordered)
                    .controlSize(.mini)
                    .accessibilityLabel("Probe \(target.name)")
            }
        }
        .padding(.vertical, 4)
    }
}
#endif
