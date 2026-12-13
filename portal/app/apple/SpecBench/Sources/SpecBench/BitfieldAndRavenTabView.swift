// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SpecBenchCore
import SymonKit

struct BitfieldAndRavenTabView: View {
    @Bindable var store: SpecBenchStore
    @State private var bitInput = "0xDEADBEEF"
    @State private var ravenOp = "differentiate"
    @State private var ravenExpr = "x**3 * sin(x)"
    @State private var ravenVar = "x"
    @State private var ravenResult: RavenCalcResponse?
    @State private var ravenErr: String?
    @State private var ravenBusy = false

    var body: some View {
        NavigationStack {
            Form {
                Section("32-Bit Register / Bitfield Inspector (Offline)") {
                    TextField("Enter Dec, 0xHex, or 0bBinary", text: $bitInput)
                        .font(.body.monospaced())
                        .autocorrectionDisabled()
                    if let info = try? EngineeringFormulasEngine.inspectBitfield(bitInput) {
                        LabeledContent("Hex", value: info.hexString).font(.body.monospaced())
                        LabeledContent("Unsigned", value: "\(info.valueUInt32)").font(.body.monospaced())
                        LabeledContent("Signed Int32", value: "\(info.signedInt32)").font(.body.monospaced())
                        LabeledContent("Byte Swapped", value: info.byteSwappedHex).font(.body.monospaced())
                        Text(info.binaryString).font(.caption.monospaced()).foregroundStyle(SpecTheme.green).textSelection(.enabled)
                        Text("Set bits: \(info.activeBits.map(String.init).joined(separator: ", "))")
                            .font(.caption2.monospaced())
                            .foregroundStyle(SpecTheme.fgSecondary)
                    } else {
                        Text("Invalid 32-bit unsigned integer").font(.caption).foregroundStyle(SpecTheme.amber)
                    }
                }

                Section("Optional RavenCalc Symbolic Engine (Cloud)") {
                    TextField("Host", text: $store.symonHost).autocorrectionDisabled()
                    Picker("Operation", selection: $ravenOp) {
                        ForEach(["differentiate", "integrate", "simplify", "solve", "evaluate"], id: \.self) {
                            Text($0.capitalized).tag($0)
                        }
                    }
                    TextField("Expression", text: $ravenExpr).font(.body.monospaced())
                    TextField("Variable", text: $ravenVar).font(.body.monospaced())
                    Button {
                        Task { await runRavenCalc() }
                    } label: {
                        HStack {
                            Text("Solve via SymonStack RavenCalc")
                            if ravenBusy { Spacer(); ProgressView() }
                        }
                    }
                    .disabled(ravenBusy)
                    .foregroundStyle(SpecTheme.green)

                    if let res = ravenResult {
                        Text(res.result.text).font(.headline.monospaced()).textSelection(.enabled)
                        Button("Log Symbolic Answer") {
                            store.logCalculation(
                                module: "RavenCalc/\(ravenOp)",
                                input: ravenExpr,
                                output: res.result.text
                            )
                        }
                    }
                    if let err = ravenErr {
                        Text(err).font(.caption).foregroundStyle(SpecTheme.amber)
                    }
                }
            }
            .navigationTitle("Bits & Symbolic CAS")
        }
    }

    private func runRavenCalc() async {
        let trimmed = ravenExpr.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !ravenBusy else { return }
        ravenBusy = true
        ravenErr = nil
        defer { ravenBusy = false }
        do {
            let tok = store.symonToken.trimmingCharacters(in: .whitespacesAndNewlines)
            let client = try SymonAPIClient(host: store.symonHost, bearerToken: tok.isEmpty ? nil : tok)
            ravenResult = try await client.computeRavenCalc(
                RavenCalcRequest(
                    operation: ravenOp,
                    expression: trimmed,
                    variable: ravenVar.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : ravenVar,
                    steps: true
                )
            )
        } catch {
            ravenErr = "Symbolic cloud endpoint unreachable: \(error.localizedDescription)"
        }
    }
}

struct NotebookTabView: View {
    @Bindable var store: SpecBenchStore
    @State private var query = ""

    private var filtered: [SpecNotebookEntry] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if q.isEmpty { return store.entries }
        return store.entries.filter {
            $0.module.lowercased().contains(q)
            || $0.inputSummary.lowercased().contains(q)
            || $0.outputSummary.lowercased().contains(q)
        }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Export & Appearance") {
                    Toggle("Editorial Dark Mode", isOn: $store.darkMode)
                    let md = SpecNotebookStore.exportMarkdown(store.entries)
                    ShareLink(item: md) {
                        Label("Share Markdown Engineering Log (\(store.entries.count))", systemImage: "square.and.arrow.up")
                    }
                    let csv = SpecNotebookStore.exportCSV(store.entries)
                    ShareLink(item: csv) {
                        Label("Share CSV Spreadsheet Export", systemImage: "tablecells")
                    }
                }

                Section("Saved Calculations (\(filtered.count))") {
                    if filtered.isEmpty {
                        Text("Log conversions, Ohm/RF runs, stackups, or RavenCalc outputs here for offline reference.")
                            .font(.caption)
                            .foregroundStyle(SpecTheme.fgSecondary)
                    } else {
                        ForEach(filtered) { item in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(item.module).font(.caption.monospaced().bold()).foregroundStyle(SpecTheme.amber)
                                    Spacer()
                                    Text(String(item.createdISO8601.prefix(10))).font(.caption2).foregroundStyle(SpecTheme.fgSecondary)
                                }
                                Text(item.inputSummary).font(.caption.monospaced()).foregroundStyle(SpecTheme.fgSecondary)
                                Text(item.outputSummary).font(.subheadline.monospaced()).textSelection(.enabled)
                            }
                            .swipeActions {
                                Button(role: .destructive) { store.deleteEntry(item.id) } label: {
                                    Label("Delete", systemImage: "trash")
                                }
                            }
                        }
                    }
                }
            }
            .searchable(text: $query, prompt: "Search engineering logs")
            .navigationTitle("SpecBench Notebook")
        }
    }
}
#endif
