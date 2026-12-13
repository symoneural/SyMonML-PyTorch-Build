// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import LocalPulseCore
import SymonKit

struct NodeAndSettingsTabView: View {
    @Bindable var store: LocalPulseStore

    var body: some View {
        NavigationStack {
            List {
                Section("Optional SymonControl Node") {
                    TextField("SymonControl Host", text: $store.symonHost)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Admin Bearer Token (Optional)", text: $store.symonToken)
                    Button {
                        Task { await store.refreshSymonNode() }
                    } label: {
                        HStack {
                            Label("Fetch GPU & Host Summary", systemImage: "arrow.clockwise")
                            Spacer()
                            if store.isLoadingNode {
                                ProgressView()
                            }
                        }
                    }
                    .disabled(store.isLoadingNode)

                    if let err = store.nodeError {
                        Text(err)
                            .font(.caption)
                            .foregroundStyle(PulseTheme.crimson)
                    }
                }

                if let overview = store.nodeOverview {
                    if let gpu = overview.gpu {
                        Section("GPU Telemetry") {
                            LabeledContent("GPU", value: gpu.name ?? "Unknown")
                            if let util = gpu.utilizationPct {
                                LabeledContent("Utilization", value: String(format: "%.0f%%", util))
                            }
                            if let used = gpu.memoryUsedMb, let total = gpu.memoryTotalMb {
                                LabeledContent("VRAM", value: String(format: "%.0f / %.0f MB", used, total))
                            }
                            if let temp = gpu.temperatureC {
                                LabeledContent("Temperature", value: String(format: "%.0f °C", temp))
                            }
                            if let power = gpu.powerDrawW {
                                LabeledContent("Power Draw", value: String(format: "%.1f W", power))
                            }
                        }
                    }

                    if let host = overview.host {
                        Section("Host Summary") {
                            if let cpu = host.cpuPercent {
                                LabeledContent("CPU Load", value: String(format: "%.1f%%", cpu))
                            }
                            if let ramUsed = host.ramUsedGb, let ramTotal = host.ramTotalGb {
                                LabeledContent("Memory", value: String(format: "%.1f / %.1f GB", ramUsed, ramTotal))
                            }
                            if let uptime = host.uptimeHr {
                                LabeledContent("Uptime", value: String(format: "%.1f hrs", uptime))
                            }
                        }
                    }
                }

                Section("Appearance & Preferences") {
                    Toggle("Dark Mode", isOn: $store.darkMode)
                }

                Section("LocalPulse Pro") {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("$6.99 One-Time Pro Unlock")
                            .font(.headline)
                        Text("Zero subscriptions. Unlocks unlimited endpoints, multi-snapshot JSON diff archive, CSV/Markdown incident reports, and live SymonControl GPU node cards.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 2)
                }
            }
            .navigationTitle("Node & Settings")
        }
    }
}
#endif
