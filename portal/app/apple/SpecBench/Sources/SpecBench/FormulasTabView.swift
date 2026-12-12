// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SpecBenchCore

struct FormulasTabView: View {
    @Bindable var store: SpecBenchStore
    @State private var selectedSection = 0

    // Ohm's Law state
    @State private var vStr = "12"
    @State private var iStr = ""
    @State private var rStr = "4"
    @State private var pStr = ""
    @State private var ohmSolution: OhmsLawSolution?
    @State private var ohmError: String?

    // RF state
    @State private var dbmStr = "30"
    @State private var distStr = "1000"
    @State private var freqStr = "2400"

    // Tolerance state
    @State private var tolItems: [ToleranceDimensionItem] = [
        ToleranceDimensionItem(label: "Bracket", nominalMM: 42.0, plusMinusMM: 0.15),
        ToleranceDimensionItem(label: "Spacer", nominalMM: 8.5, plusMinusMM: 0.08),
    ]
    @State private var newLabel = ""
    @State private var newNominal = "10.0"
    @State private var newTol = "0.10"

    // Thermal state
    @State private var wattsStr = "120"
    @State private var ambStr = "28"
    @State private var rjcStr = "0.18"
    @State private var rcsStr = "0.08"
    @State private var rsaStr = "0.24"

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Picker("Solver", selection: $selectedSection) {
                    Text("Ohm").tag(0)
                    Text("RF dBm").tag(1)
                    Text("Stackup").tag(2)
                    Text("Thermal").tag(3)
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 16)
                .padding(.vertical, 8)

                Form {
                    switch selectedSection {
                    case 0: ohmView
                    case 1: rfView
                    case 2: stackupView
                    default: thermalView
                    }
                }
            }
            .navigationTitle("Engineering Solvers")
        }
    }

    @ViewBuilder
    private var ohmView: some View {
        Section("Leave Any 2 Fields Blank") {
            fieldRow("Voltage (V)", text: $vStr)
            fieldRow("Current (A)", text: $iStr)
            fieldRow("Resistance (Ω)", text: $rStr)
            fieldRow("Power (W)", text: $pStr)
            HStack {
                Button("Solve") {
                    do {
                        let sol = try EngineeringFormulasEngine.solveOhmsLaw(
                            voltage: Double(vStr),
                            current: Double(iStr),
                            resistance: Double(rStr),
                            power: Double(pStr)
                        )
                        ohmSolution = sol
                        ohmError = nil
                    } catch {
                        ohmError = String(describing: error)
                    }
                }
                .buttonStyle(.borderedProminent)
                .tint(SpecTheme.green)

                Button("Reset") {
                    vStr = ""; iStr = ""; rStr = ""; pStr = ""
                    ohmSolution = nil; ohmError = nil
                }
                .buttonStyle(.bordered)
            }
        }

        if let err = ohmError {
            Section("Validation") { Text(err).foregroundStyle(SpecTheme.amber) }
        }
        if let sol = ohmSolution {
            Section("Solution") {
                Text(String(format: "V = %.4g V | I = %.4g A", sol.voltageV, sol.currentA)).font(.headline.monospaced())
                Text(String(format: "R = %.4g Ω | P = %.4g W", sol.resistanceOhm, sol.powerW)).font(.headline.monospaced())
                Button("Log to Notebook") {
                    store.logCalculation(
                        module: "OhmLaw",
                        input: "V=\(vStr) I=\(iStr) R=\(rStr) P=\(pStr)",
                        output: String(format: "V=%.4gV I=%.4gA R=%.4gΩ P=%.4gW", sol.voltageV, sol.currentA, sol.resistanceOhm, sol.powerW)
                    )
                }
            }
        }
    }

    @ViewBuilder
    private var rfView: some View {
        Section("RF Power & Free-Space Path Loss") {
            fieldRow("Power (dBm)", text: $dbmStr)
            fieldRow("Distance (m)", text: $distStr)
            fieldRow("Frequency (MHz)", text: $freqStr)
        }
        let rf = EngineeringFormulasEngine.solveRF(
            dbm: Double(dbmStr) ?? 0,
            distanceMeters: Double(distStr),
            frequencyMHz: Double(freqStr)
        )
        Section("Results") {
            Text(String(format: "%.5g mW · %.5g W", rf.milliwatts, rf.watts)).font(.headline.monospaced())
            Text(String(format: "Vrms (50Ω) = %.4g V", rf.rmsVolts50Ohm)).font(.subheadline.monospaced())
            if let fspl = rf.freeSpaceLossDB {
                Text(String(format: "FSPL = %.2f dB", fspl)).font(.subheadline.monospaced()).foregroundStyle(SpecTheme.amber)
            }
            Button("Log RF Run") {
                store.logCalculation(
                    module: "RF/FSPL",
                    input: "\(dbmStr) dBm @ \(freqStr)MHz \(distStr)m",
                    output: String(format: "%.4g W, Vrms=%.3gV, FSPL=%.2fdB", rf.watts, rf.rmsVolts50Ohm, rf.freeSpaceLossDB ?? 0)
                )
            }
        }
    }

    @ViewBuilder
    private var stackupView: some View {
        let res = EngineeringFormulasEngine.analyzeToleranceStackup(tolItems)
        Section("Stackup Summary (mm)") {
            Text(String(format: "Nominal: %.3f mm", res.nominalSumMM)).font(.headline.monospaced())
            Text(String(format: "Worst Case: %.3f ± %.3f [%.3f .. %.3f]", res.nominalSumMM, res.worstCasePlusMinusMM, res.minWorstMM, res.maxWorstMM))
                .font(.caption.monospaced())
            Text(String(format: "RSS (3σ): %.3f ± %.3f [%.3f .. %.3f]", res.nominalSumMM, res.rss3SigmaPlusMinusMM, res.minRSSMM, res.maxRSSMM))
                .font(.caption.monospaced())
                .foregroundStyle(SpecTheme.green)
        }
        Section("Dimensions (\(tolItems.count))") {
            ForEach(tolItems) { item in
                HStack {
                    Text(item.label)
                    Spacer()
                    Text(String(format: "%.3f ± %.3f mm", item.nominalMM, item.plusMinusMM)).font(.caption.monospaced())
                }
            }
            .onDelete { idxs in tolItems.remove(atOffsets: idxs) }
        }
        Section("Add Part") {
            TextField("Part Label", text: $newLabel)
            fieldRow("Nominal (mm)", text: $newNominal)
            fieldRow("± Tolerance (mm)", text: $newTol)
            Button("Add to Stackup") {
                let lbl = newLabel.trimmingCharacters(in: .whitespacesAndNewlines)
                if let nom = Double(newNominal), let tol = Double(newTol) {
                    tolItems.append(ToleranceDimensionItem(label: lbl.isEmpty ? "Part \(tolItems.count + 1)" : lbl, nominalMM: nom, plusMinusMM: tol))
                    newLabel = ""
                }
            }
        }
    }

    @ViewBuilder
    private var thermalView: some View {
        Section("Thermal Stack Inputs") {
            fieldRow("Load Power (W)", text: $wattsStr)
            fieldRow("Ambient (°C)", text: $ambStr)
            fieldRow("Rjc (°C/W)", text: $rjcStr)
            fieldRow("Rcs TIM (°C/W)", text: $rcsStr)
            fieldRow("Rsa Heatsink (°C/W)", text: $rsaStr)
        }
        if let th = try? EngineeringFormulasEngine.solveThermalBudget(
            powerWatts: Double(wattsStr) ?? 0,
            ambientC: Double(ambStr) ?? 25,
            rjcCPerW: Double(rjcStr) ?? 0,
            rcsCPerW: Double(rcsStr) ?? 0,
            rsaCPerW: Double(rsaStr) ?? 0
        ) {
            Section("Thermal Result") {
                Text(String(format: "Junction Temp Tj = %.1f °C", th.junctionTempC))
                    .font(.headline.monospaced())
                    .foregroundStyle(th.marginToMaxC < 15 ? SpecTheme.amber : SpecTheme.green)
                Text(String(format: "Margin to 105°C = %.1f °C | Rθ total = %.3f °C/W", th.marginToMaxC, th.totalThermalResistanceCPerW))
                    .font(.caption.monospaced())
                Text(String(format: "Airflow Needed (ΔT=10°C) ≈ %.1f CFM", th.requiredCFMForDeltaT))
                    .font(.caption.monospaced())
            }
        }
    }

    private func fieldRow(_ label: String, text: Binding<String>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("—", text: text)
                .multilineTextAlignment(.trailing)
                .font(.body.monospaced())
                #if os(iOS)
                .keyboardType(.numbersAndPunctuation)
                #endif
                .frame(maxWidth: 140)
        }
    }
}
#endif
