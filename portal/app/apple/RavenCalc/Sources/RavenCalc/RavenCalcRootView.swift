// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Observation
import SwiftUI
import SymonKit

@MainActor
@Observable
public final class RavenCalcViewModel {
    public var host: String = "https://symoneural.com"
    public var operation: String = "differentiate"
    public var expression: String = "x**3 * sin(x)"
    public var variable: String = "x"
    public var showSteps: Bool = true
    public var result: RavenCalcResponse?
    public var errorText: String?
    public var isWorking: Bool = false

    public static let operations = [
        "differentiate", "integrate", "evaluate", "limit", "series", "simplify", "solve"
    ]

    public init() {}

    public func compute() async {
        let expr = expression.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !expr.isEmpty, !isWorking else { return }
        isWorking = true
        errorText = nil
        defer { isWorking = false }

        do {
            let client = try SymonAPIClient(host: host)
            result = try await client.computeRavenCalc(
                RavenCalcRequest(
                    operation: operation,
                    expression: expr,
                    variable: variable.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : variable,
                    steps: showSteps
                )
            )
        } catch {
            errorText = String(describing: error)
        }
    }
}

public struct RavenCalcRootView: View {
    @State private var model = RavenCalcViewModel()

    public init() {}

    public var body: some View {
        NavigationStack {
            Form {
                Section("SymonStack Engine") {
                    TextField("Host", text: $model.host)
                    Picker("Operation", selection: $model.operation) {
                        ForEach(RavenCalcViewModel.operations, id: \.self) { op in
                            Text(op.capitalized).tag(op)
                        }
                    }
                    TextField("Expression", text: $model.expression)
                    TextField("Variable", text: $model.variable)
                    Toggle("Include Steps", isOn: $model.showSteps)
                    Button("Compute") {
                        Task { await model.compute() }
                    }
                    .disabled(model.isWorking)
                }

                if let err = model.errorText {
                    Section("Error") {
                        Text(err).foregroundStyle(.red)
                    }
                }

                if let res = model.result {
                    Section("Result") {
                        Text(res.result.text).font(.headline)
                        Text("LaTeX: \(res.result.latex)")
                            .font(.footnote.monospaced())
                            .foregroundStyle(.secondary)
                        if let note = res.note, !note.isEmpty {
                            Text(note).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if let rounds = res.derivation?.rounds, !rounds.isEmpty {
                        Section("Derivation Steps") {
                            ForEach(rounds, id: \.order) { round in
                                ForEach(Array(round.steps.enumerated()), id: \.offset) { _, step in
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(step.rule).font(.subheadline.bold())
                                        Text("At: \(step.at) -> \(step.gives)")
                                            .font(.footnote.monospaced())
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("RavenCalc")
        }
    }
}
