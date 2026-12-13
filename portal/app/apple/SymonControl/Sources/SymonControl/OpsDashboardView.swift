// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct OpsDashboardView: View {
    @Bindable var store: SymonControlStore
    @State private var confirmToggle = false
    @State private var pendingSwitchState = false

    var body: some View {
        NavigationStack {
            List {
                if let err = store.errorText, !err.isEmpty {
                    Section {
                        Text(err)
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }

                if store.ops == nil {
                    Section("Connect Your Workstation") {
                        Text("Sign in as Owner or paste an Admin Bearer Token to monitor GPU training, storage, billing, and control Symon from anywhere.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Button("Sign In / Connect Server") {
                            store.showSettings = true
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }

                if let ops = store.ops {
                    Section("Quick Controls") {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Customer Chat")
                                    .font(.headline)
                                Text(ops.activeChatModel?.label ?? "Symon 27B")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Toggle("", isOn: Binding(
                                get: { ops.customerChatEnabled },
                                set: { newVal in
                                    pendingSwitchState = newVal
                                    confirmToggle = true
                                }
                            ))
                            .labelsHidden()
                        }

                        if let status = store.statusMessage {
                            Text(status)
                                .font(.caption)
                                .foregroundStyle(.green)
                        }
                    }

                    if let wd = ops.watchdog {
                        Section("Active Training · \(wd.currentStage ?? "Pipeline")") {
                            let step = wd.latestStep ?? 0
                            let target = max(1, wd.targetStep ?? 1)
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text("Status: \(wd.status?.uppercased() ?? "UNKNOWN")")
                                        .font(.subheadline.bold())
                                        .foregroundStyle((wd.status == "running") ? .green : .orange)
                                    Spacer()
                                    Text("Step \(step) / \(target)")
                                        .font(.caption.monospaced())
                                }
                                ProgressView(value: Double(step), total: Double(target))
                                HStack(spacing: 16) {
                                    if let loss = wd.latestLoss {
                                        Text(String(format: "Loss %.4f", loss)).font(.caption.monospaced())
                                    }
                                    if let val = wd.latestValLoss {
                                        Text(String(format: "Val %.4f", val)).font(.caption.monospaced())
                                    }
                                }
                                .foregroundStyle(.secondary)
                            }
                        }
                    }

                    if ops.gpu != nil || ops.host != nil {
                        Section("Hardware Telemetry & Specs") {
                            if let gpu = ops.gpu {
                                MetricRow(
                                    label: gpu.name ?? "GPU",
                                    value: "\(Int(gpu.utilizationPct ?? 0))% · \(Int(gpu.temperatureC ?? 0))°C"
                                )
                                MetricRow(
                                    label: "VRAM",
                                    value: "\(Int(gpu.memoryUsedMb ?? 0)) / \(Int(gpu.memoryTotalMb ?? 0)) MiB"
                                )
                                if let watts = gpu.powerDrawW {
                                    let powerVal = gpu.powerLimitW.map { String(format: "%.1f / %.0f W", watts, $0) }
                                        ?? String(format: "%.1f W", watts)
                                    MetricRow(label: "Power Draw", value: powerVal)
                                }
                                let specParts: [String] = [
                                    gpu.driverVersion.map { "Driver \($0)" },
                                    gpu.cudaVersion.map { "CUDA \($0)" },
                                    (gpu.pcieGen != nil && gpu.pcieWidth != nil)
                                        ? "PCIe Gen\(gpu.pcieGen!) x\(gpu.pcieWidth!)" : nil,
                                    gpu.smCount.map { "\($0) SMs" },
                                ].compactMap { $0 }
                                if !specParts.isEmpty {
                                    MetricRow(label: "GPU Specs", value: specParts.joined(separator: " · "))
                                }
                                let clockParts: [String] = [
                                    gpu.smClockMhz.map { "SM \($0) MHz" },
                                    gpu.memClockMhz.map { "Mem \($0) MHz" },
                                    gpu.fanPct.map { "Fan \($0)%" },
                                ].compactMap { $0 }
                                if !clockParts.isEmpty {
                                    MetricRow(label: "Clocks & Fan", value: clockParts.joined(separator: " · "))
                                }
                            }
                            if let mode = ops.gpuComputeMode?.summary, !mode.isEmpty {
                                let shortMode = mode.components(separatedBy: " | ").first ?? mode
                                MetricRow(label: "Compute Mode", value: shortMode)
                            }
                            if let host = ops.host {
                                MetricRow(
                                    label: "Host RAM",
                                    value: String(
                                        format: "%.1f / %.1f GB (%.1f GB free)",
                                        host.ramUsedGb ?? 0,
                                        host.ramTotalGb ?? 0,
                                        host.ramAvailableGb ?? 0
                                    )
                                )
                                if let cpuPct = host.cpuPercent {
                                    let coresTag = host.cpuCores.map { " (\($0)c)" } ?? ""
                                    MetricRow(label: "CPU Load", value: String(format: "%.1f%%%@", cpuPct, coresTag))
                                }
                                if let cpuModel = host.cpuModel, !cpuModel.isEmpty {
                                    MetricRow(label: "CPU", value: cpuModel)
                                }
                                let sysParts: [String] = [
                                    host.kernel,
                                    host.uptimeHr.map { String(format: "Up %.1fh", $0) },
                                ].compactMap { $0 }
                                if !sysParts.isEmpty {
                                    MetricRow(label: "Host OS", value: sysParts.joined(separator: " · "))
                                }
                            }
                        }
                    }

                    if (ops.drives != nil && !(ops.drives?.isEmpty ?? true)) || ops.storage != nil {
                        Section("Physical Disks, MinIO & SymonCloud") {
                            ForEach(ops.drives ?? []) { drv in
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text(drv.label).font(.subheadline.monospaced().bold())
                                        if let role = drv.role, !role.isEmpty {
                                            Text(role)
                                                .font(.caption2.monospaced())
                                                .foregroundStyle(.secondary)
                                        }
                                        Spacer()
                                        Text(String(format: "%.1f GB free (%.0f%%)", drv.freeGb, drv.pctUsed))
                                            .font(.caption.monospaced())
                                            .foregroundStyle(.secondary)
                                    }
                                    ProgressView(value: drv.pctUsed, total: 100.0)
                                }
                            }
                            if let minio = ops.storage?.minioBucket {
                                MetricRow(
                                    label: "MinIO Live Bucket (\(minio.bucket))",
                                    value: "\(minio.objectCount) objs · \(String(format: "%.2f", minio.totalGib)) GiB (\(minio.ok ? "online" : "offline"))"
                                )
                                if let stranded = minio.strandedPrecutoverStore, stranded.exists {
                                    MetricRow(
                                        label: "Pre-Cutover MinIO Backup",
                                        value: "\(stranded.xlMetaObjects) objs · \(String(format: "%.2f", stranded.totalGib)) GiB (\(stranded.status))"
                                    )
                                }
                            }
                            if let weights = ops.storage?.unsynchronizedArtifacts?.trainingWeights {
                                MetricRow(
                                    label: "Unsynced Training Weights",
                                    value: String(format: "%d / %d (%.2f GiB)", weights.notInLiveMinioCount, weights.totalCount, weights.notInLiveMinioGib)
                                )
                            }
                            if let bk = ops.storage?.backups {
                                MetricRow(
                                    label: "SQLite WAL Backups",
                                    value: "\(bk.snapshotCount) snapshots"
                                )
                            }
                            if let devCloud = ops.storage?.symoncloud?.devStorage {
                                MetricRow(
                                    label: "SymonCloud 30 TB Catalog",
                                    value: "\(devCloud.catalogCount) artifacts"
                                )
                            }
                            if let tail = ops.rcloneTail, !tail.isEmpty {
                                Text("Personal Drive Bisync: \(tail)")
                                    .font(.caption2.monospaced())
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }

                    if let billing = ops.billing {
                        Section("Revenue & Hardware Reinvestment") {
                            let rev = billing.revenueUsd ?? 0
                            let target = billing.hardwareGoal?.targetUsd ?? 3000
                            MetricRow(label: "Stripe Mode", value: (billing.stripe?.mode ?? "test").uppercased())
                            MetricRow(label: "Revenue Collected", value: String(format: "$%.2f / $%.0f", rev, target))
                            MetricRow(label: "Tokens Sold", value: "\(billing.tokensSold ?? 0)")
                            MetricRow(label: "B2B Inquiries", value: "\(billing.inquiriesCount ?? 0)")
                        }
                    }
                }
            }
            .navigationTitle("SymonControl")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        store.showSettings = true
                    } label: {
                        Image(systemName: "person.crop.circle.badge.checkmark")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await store.refreshAll() }
                    } label: {
                        if store.isRefreshing {
                            ProgressView()
                        } else {
                            Image(systemName: "arrow.clockwise")
                        }
                    }
                }
            }
            .refreshable {
                await store.refreshAll()
            }
            .alert(
                pendingSwitchState ? "Turn Customer Chat ON?" : "Pause Customer Chat?",
                isPresented: $confirmToggle
            ) {
                Button("Cancel", role: .cancel) {}
                Button(pendingSwitchState ? "Turn ON" : "Pause", role: pendingSwitchState ? .none : .destructive) {
                    Task { await store.toggleCustomerChat(pendingSwitchState) }
                }
            } message: {
                Text(
                    pendingSwitchState
                        ? "Paying customers and API keys will immediately use the CPU model on :9200."
                        : "Stops customer chat & Symon Dot inference immediately while keeping admin/IDE tools online."
                )
            }
        }
    }
}

private struct MetricRow: View {
    let label: String
    let value: String

    var body: some View {
        HStack {
            Text(label).foregroundStyle(.secondary)
            Spacer()
            Text(value).font(.subheadline.monospaced())
        }
    }
}
