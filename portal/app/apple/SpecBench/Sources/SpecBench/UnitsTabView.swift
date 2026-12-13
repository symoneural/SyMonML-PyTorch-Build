// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SpecBenchCore

struct UnitsTabView: View {
    @Bindable var store: SpecBenchStore
    @State private var dimension: EngineeringDimension = .length
    @State private var sourceUnitId: String = "in"
    @State private var inputText: String = "1.0"

    private var currentUnits: [EngineeringUnit] {
        dimension.units
    }

    private var selectedUnit: EngineeringUnit {
        currentUnits.first(where: { $0.id == sourceUnitId }) ?? currentUnits[0]
    }

    private var parsedValue: Double {
        Double(inputText.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0.0
    }

    private var rows: [UnitConversionRow] {
        UnitDimensionEngine.convertAll(value: parsedValue, from: selectedUnit, in: dimension)
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Dimension & Input") {
                    Picker("Dimension", selection: $dimension) {
                        ForEach(EngineeringDimension.allCases) { d in
                            Text(d.title).tag(d)
                        }
                    }
                    .onChange(of: dimension) { _, nextDim in
                        sourceUnitId = nextDim.units.first?.id ?? ""
                    }

                    HStack {
                        TextField("Value", text: $inputText)
                            .font(.title3.monospaced())
                            #if os(iOS)
                            .keyboardType(.numbersAndPunctuation)
                            #endif
                        Picker("Unit", selection: $sourceUnitId) {
                            ForEach(currentUnits) { u in
                                Text("\(u.symbol) (\(u.name))").tag(u.id)
                            }
                        }
                        .labelsHidden()
                    }

                    Button {
                        let summary = rows.prefix(4).map { String(format: "%.4g %@", $0.value, $0.symbol) }.joined(separator: " | ")
                        store.logCalculation(
                            module: "Units/\(dimension.title)",
                            input: "\(inputText) \(selectedUnit.symbol)",
                            output: summary
                        )
                    } label: {
                        Label("Log Conversion to Notebook", systemImage: "bookmark.fill")
                    }
                    .foregroundStyle(SpecTheme.green)
                }

                Section("All Equivalents (100% Offline)") {
                    ForEach(rows) { row in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.name).font(.subheadline)
                                Text(row.symbol).font(.caption.monospaced()).foregroundStyle(SpecTheme.fgSecondary)
                            }
                            Spacer()
                            Text(formatEngineeringNumber(row.value))
                                .font(.body.monospaced().weight(row.id == selectedUnit.id ? .bold : .regular))
                                .foregroundStyle(row.id == selectedUnit.id ? SpecTheme.amber : SpecTheme.fg)
                                .textSelection(.enabled)
                        }
                        .accessibilityLabel("\(row.name): \(formatEngineeringNumber(row.value)) \(row.symbol)")
                    }
                }
            }
            .navigationTitle("SpecBench Units")
        }
    }

    private func formatEngineeringNumber(_ val: Double) -> String {
        if val == 0 { return "0" }
        let mag = abs(val)
        if mag >= 1e6 || mag < 1e-4 {
            return String(format: "%.5e", val)
        }
        return String(format: "%.6g", val)
    }
}
#endif
