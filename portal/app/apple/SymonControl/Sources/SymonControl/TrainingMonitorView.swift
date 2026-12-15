// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct TrainingMonitorView: View {
    @Bindable var store: SymonControlStore
    @State private var liveStreamEnabled = true
    @State private var pollIntervalSec: Int = 5
    @State private var showRawNvidiaSmi = true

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

                Section {
                    HStack {
                        HStack(spacing: 8) {
                            Circle()
                                .fill(liveStreamEnabled ? Color.green : Color.secondary)
                                .frame(width: 10, height: 10)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(liveStreamEnabled ? "Live Stream ON · \(pollIntervalSec)s" : "Live Stream Paused")
                                    .font(.subheadline.bold())
                                if let updated = store.trainingLastUpdated {
                                    Text("Updated \(updated.formatted(date: .omitted, time: .standard))")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                        Spacer()
                        Toggle("", isOn: $liveStreamEnabled)
                            .labelsHidden()
                    }
                    Picker("Cadence", selection: $pollIntervalSec) {
                        Text("3s").tag(3)
                        Text("5s").tag(5)
                        Text("10s").tag(10)
                    }
                    .pickerStyle(.segmented)
                }

                if let mon = store.trainingMonitor {
                    trainingOverviewSection(mon)
                    lossCurveSection(mon)
                    hardwareReadoutSection(mon)
                    processSection(mon)
                    if let smi = mon.gpu?.nvidiaSmiRaw, !smi.isEmpty {
                        terminalBlockSection(
                            title: "Live nvidia-smi Readout",
                            text: smi,
                            expanded: $showRawNvidiaSmi
                        )
                    }
                    if let log = mon.logText, !log.isEmpty {
                        logStreamSection(mon, text: log)
                    }
                    if let stages = mon.watchdog?.stages, !stages.isEmpty {
                        pipelineStagesSection(mon.watchdog?.pipeline ?? "Pipeline", stages: stages)
                    }
                } else {
                    Section("Live Training Stream") {
                        Text("Connecting to trainer telemetry…")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Button("Load Training Telemetry") {
                            Task { await store.refreshTrainingMonitor() }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
            }
            .navigationTitle("Live Training")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await store.refreshTrainingMonitor() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                }
            }
            .refreshable {
                await store.refreshTrainingMonitor()
            }
            .task(id: "\(liveStreamEnabled)-\(pollIntervalSec)") {
                await store.refreshTrainingMonitor()
                guard liveStreamEnabled else { return }
                while !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: UInt64(pollIntervalSec) * 1_000_000_000)
                    if Task.isCancelled { break }
                    await store.refreshTrainingMonitor()
                }
            }
        }
    }

    @ViewBuilder
    private func trainingOverviewSection(_ mon: TrainingMonitorResponse) -> some View {
        let metrics = mon.metrics
        let wd = mon.watchdog
        let step = metrics?.step ?? wd?.latestStep ?? 0
        let target = max(1, metrics?.maxSteps ?? wd?.targetStep ?? 1)
        let pct = metrics?.progressPct ?? (Double(step) * 100.0 / Double(target))
        let running = (mon.isTraining == true) || (wd?.status == "running")
        let title = mon.model?.name ?? wd?.currentStage ?? "Symon Training"

        Section("Active Run · \(title)") {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text(running ? "RUNNING" : (wd?.status?.uppercased() ?? "IDLE"))
                        .font(.caption.monospaced().bold())
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(running ? Color.green.opacity(0.2) : Color.orange.opacity(0.2))
                        .foregroundStyle(running ? Color.green : Color.orange)
                        .clipShape(Capsule())
                    if let stage = metrics?.stage ?? wd?.currentStage {
                        Text(stage)
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                    Spacer()
                }

                HStack {
                    Text("Step \(step) / \(target)")
                        .font(.headline.monospaced())
                    Spacer()
                    Text(String(format: "%.1f%%", pct))
                        .font(.subheadline.monospaced().bold())
                        .foregroundStyle(.green)
                }

                ProgressView(value: min(max(0, Double(step)), Double(target)), total: Double(target))

                HStack {
                    if let eta = metrics?.eta {
                        Text("ETA \(eta)")
                    }
                    if let seen = metrics?.tokensSeenM {
                        Text("· \(String(format: "%.2fM", seen)) tok seen")
                    }
                    Spacer()
                }
                .font(.caption.monospaced())
                .foregroundStyle(.secondary)
            }
            .padding(.vertical, 4)

            if let loss = metrics?.loss ?? wd?.latestLoss {
                TrainMetricRow(label: "Train Loss", value: String(format: "%.4f", loss))
            }
            if let val = metrics?.valLoss ?? wd?.latestValLoss {
                let pplStr = metrics?.ppl.map { String(format: " (ppl %.1f)", $0) } ?? ""
                TrainMetricRow(label: "Val Loss", value: String(format: "%.4f%@", val, pplStr))
            }
            if let tps = metrics?.tokPerSec {
                let secStr = metrics?.secPerStep.map { String(format: " · %.1fs/step", $0) } ?? ""
                TrainMetricRow(label: "Throughput", value: "\(tps) tok/s\(secStr)")
            }
            if metrics?.lr != nil || metrics?.gnorm != nil {
                let lrText = metrics?.lr ?? "—"
                let gnText = metrics?.gnorm.map { String(format: " · gnorm %.2f", $0) } ?? ""
                TrainMetricRow(label: "LR & Grad", value: "\(lrText)\(gnText)")
            }
            if let vp = metrics?.vramPeakGb {
                let resStr = metrics?.vramReservedGb.map { String(format: " / %.2f GB res", $0) } ?? ""
                TrainMetricRow(label: "Trainer VRAM", value: String(format: "%.2f GB peak%@", vp, resStr))
            }
            if let adaptive = metrics?.adaptive, !adaptive.isEmpty {
                TrainMetricRow(label: "Adaptive Spec", value: adaptive)
            }
        }
    }

    @ViewBuilder
    private func lossCurveSection(_ mon: TrainingMonitorResponse) -> some View {
        let points = Array((mon.metrics?.lossHistory ?? []).suffix(48))
        let evals = mon.metrics?.evalHistory ?? []
        if points.count >= 2 {
            let losses = points.map(\.loss) + evals.map(\.valLoss)
            let minVal = (losses.min() ?? 0.0) * 0.96
            let maxVal = max((losses.max() ?? 1.0) * 1.02, minVal + 0.05)

            Section("Loss Telemetry (\(points.count) samples)") {
                VStack(alignment: .leading, spacing: 6) {
                    GeometryReader { geo in
                        let w = max(geo.size.width, 1)
                        let h = max(geo.size.height, 1)
                        let minStep = points.first?.step ?? 0
                        let maxStep = max((points.last?.step ?? minStep) + 1, minStep + 1)

                        ZStack {
                            Path { path in
                                for (idx, pt) in points.enumerated() {
                                    let x = CGFloat(idx) / CGFloat(max(1, points.count - 1)) * w
                                    let normY = (pt.loss - minVal) / (maxVal - minVal)
                                    let y = h - CGFloat(normY) * h
                                    if idx == 0 {
                                        path.move(to: CGPoint(x: x, y: y))
                                    } else {
                                        path.addLine(to: CGPoint(x: x, y: y))
                                    }
                                }
                            }
                            .stroke(Color.green, lineWidth: 2)

                            ForEach(evals) { ev in
                                if ev.step >= minStep && ev.step <= maxStep {
                                    let normX = CGFloat(ev.step - minStep) / CGFloat(max(1, maxStep - minStep))
                                    let normY = (ev.valLoss - minVal) / (maxVal - minVal)
                                    Circle()
                                        .fill(Color.orange)
                                        .frame(width: 7, height: 7)
                                        .position(x: normX * w, y: h - CGFloat(normY) * h)
                                }
                            }
                        }
                    }
                    .frame(height: 92)
                    .padding(.vertical, 4)

                    HStack {
                        Text("Step \(points.first?.step ?? 0)→\(points.last?.step ?? 0)")
                        Spacer()
                        Text(String(format: "Range %.2f – %.2f", minVal, maxVal))
                    }
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder
    private func hardwareReadoutSection(_ mon: TrainingMonitorResponse) -> some View {
        Section("Hardware Readout") {
            if let gpu = mon.gpu {
                TrainMetricRow(
                    label: gpu.name ?? "GPU",
                    value: "\(Int(gpu.utilizationPct ?? 0))% · \(Int(gpu.temperatureC ?? 0))°C"
                )
                TrainMetricRow(
                    label: "VRAM",
                    value: "\(Int(gpu.memoryUsedMb ?? 0)) / \(Int(gpu.memoryTotalMb ?? 0)) MiB"
                )
                if let usedPct = gpu.vramUsedPct {
                    ProgressView(value: min(100, max(0, usedPct)), total: 100)
                }
                if let watts = gpu.powerDrawW {
                    let lim = gpu.powerLimitW.map { String(format: "%.1f / %.0f W", watts, $0) } ?? String(format: "%.1f W", watts)
                    TrainMetricRow(label: "Power Draw", value: lim)
                }
                let clocks: [String] = [
                    gpu.smClockMhz.map { "SM \($0) MHz" },
                    gpu.memClockMhz.map { "Mem \($0) MHz" },
                    gpu.fanPct.map { "Fan \($0)%" },
                ].compactMap { $0 }
                if !clocks.isEmpty {
                    TrainMetricRow(label: "Clocks & Fan", value: clocks.joined(separator: " · "))
                }
                let specs: [String] = [
                    gpu.driverVersion.map { "Driver \($0)" },
                    gpu.cudaVersion.map { "CUDA \($0)" },
                    (gpu.pcieGen != nil && gpu.pcieWidth != nil) ? "PCIe Gen\(gpu.pcieGen!) x\(gpu.pcieWidth!)" : nil,
                    gpu.smCount.map { "\($0) SMs" },
                ].compactMap { $0 }
                if !specs.isEmpty {
                    TrainMetricRow(label: "GPU Specs", value: specs.joined(separator: " · "))
                }
            }
            if let mode = mon.gpuComputeMode?.summary, !mode.isEmpty {
                TrainMetricRow(
                    label: "Compute Mode",
                    value: mode.components(separatedBy: " | ").first ?? mode
                )
            }
            if let host = mon.host {
                TrainMetricRow(
                    label: "Host RAM",
                    value: String(
                        format: "%.1f / %.1f GB (%.1f GB free)",
                        host.ramUsedGb ?? 0,
                        host.ramTotalGb ?? 0,
                        host.ramAvailableGb ?? 0
                    )
                )
                if let cpuPct = host.cpuPercent {
                    let loadStr = host.load1m.map { String(format: " · load %.2f", $0) } ?? ""
                    let coresStr = host.cpuCores.map { "\($0)c · " } ?? ""
                    TrainMetricRow(label: "CPU", value: "\(coresStr)\(String(format: "%.1f%%", cpuPct))\(loadStr)")
                }
                if let cpuModel = host.cpuModel, !cpuModel.isEmpty {
                    TrainMetricRow(label: "Processor", value: cpuModel)
                }
                if let up = host.uptimeHr {
                    let k = host.kernel.map { "\($0) · " } ?? ""
                    TrainMetricRow(label: "Kernel / Up", value: "\(k)\(String(format: "%.1fh", up))")
                }
            }
        }
    }

    @ViewBuilder
    private func processSection(_ mon: TrainingMonitorResponse) -> some View {
        if let procs = mon.liveProcesses, !procs.isEmpty {
            Section("Live OS Processes (\(procs.count))") {
                ForEach(procs) { p in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("PID \(p.pid)\(p.isWatchdog == true ? " · Watchdog" : " · Trainer")")
                                .font(.caption.monospaced().bold())
                                .foregroundStyle(p.isWatchdog == true ? Color.secondary : Color.green)
                            Spacer()
                            if let cpu = p.cpuPct, let mem = p.memPct {
                                Text(String(format: "CPU %.0f%% · MEM %.1f%%", cpu, mem))
                                    .font(.caption.monospaced())
                            }
                        }
                        if let cmd = p.cmd {
                            Text(cmd)
                                .font(.caption2.monospaced())
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                    }
                    .padding(.vertical, 2)
                }
            }
        }
    }

    @ViewBuilder
    private func terminalBlockSection(title: String, text: String, expanded: Binding<Bool>) -> some View {
        Section(title) {
            DisclosureGroup(expanded.wrappedValue ? "Hide Output" : "Show Output", isExpanded: expanded) {
                ScrollView(.horizontal, showsIndicators: true) {
                    Text(text)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(.green)
                        .textSelection(.enabled)
                        .padding(8)
                }
                .background(Color.black.opacity(0.85))
                .clipShape(RoundedRectangle(cornerRadius: 8))
            }
        }
    }

    @ViewBuilder
    private func logStreamSection(_ mon: TrainingMonitorResponse, text: String) -> some View {
        let total = mon.logTotalLines ?? text.components(separatedBy: .newlines).count
        Section("Training Log Stream · \(total) lines") {
            ScrollView(.horizontal, showsIndicators: true) {
                Text(text)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
                    .padding(8)
            }
            .background(Color.black.opacity(0.85))
            .clipShape(RoundedRectangle(cornerRadius: 8))
        }
    }

    @ViewBuilder
    private func pipelineStagesSection(_ pipelineName: String, stages: [WatchdogStageSummary]) -> some View {
        Section("Watchdog Ladder · \(pipelineName)") {
            ForEach(stages) { st in
                HStack {
                    Text(st.name)
                        .font(.caption.monospaced())
                    Spacer()
                    let rTag = (st.restarts ?? 0) > 0 ? " (r\(st.restarts!))" : ""
                    Text("\(st.status.uppercased())\(rTag)")
                        .font(.caption2.monospaced().bold())
                        .foregroundStyle(
                            st.status == "completed" ? Color.green : (st.status == "running" ? Color.cyan : Color.secondary)
                        )
                }
            }
        }
    }
}

private struct TrainMetricRow: View {
    let label: String
    let value: String

    var body: some View {
        HStack(alignment: .top) {
            Text(label)
                .foregroundStyle(.secondary)
            Spacer(minLength: 8)
            Text(value)
                .font(.caption.monospaced())
                .multilineTextAlignment(.trailing)
        }
    }
}
