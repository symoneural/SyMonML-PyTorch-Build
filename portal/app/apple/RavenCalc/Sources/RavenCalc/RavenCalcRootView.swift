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
    public var lower: String = ""
    public var upper: String = ""
    public var point: String = "0"
    public var atText: String = "x=2"
    public var showSteps: Bool = true
    public var includeDerivativeOverlay: Bool = false
    public var result: RavenCalcResponse?
    public var plotResult: RavenCalcPlotResponse?
    public var errorText: String?
    public var isWorking: Bool = false

    public static let operations = [
        "differentiate", "integrate", "solve", "simplify", "evaluate",
        "limit", "series", "factor", "expand", "plot",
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
            if operation == "plot" {
                plotResult = try await client.plotRavenCalc(
                    RavenCalcPlotRequest(
                        expression: expr,
                        variable: variable.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "x" : variable,
                        x_min: -10.0,
                        x_max: 10.0,
                        samples: 160,
                        include_derivative: includeDerivativeOverlay
                    )
                )
            } else {
                var parsedAt: [String: String]? = nil
                if operation == "evaluate" {
                    var map: [String: String] = [:]
                    for part in atText.split(separator: ",") {
                        let kv = part.split(separator: "=", maxSplits: 1)
                        if kv.count == 2 {
                            map[String(kv[0]).trimmingCharacters(in: .whitespaces)] =
                                String(kv[1]).trimmingCharacters(in: .whitespaces)
                        }
                    }
                    if !map.isEmpty { parsedAt = map }
                }
                let cleanVar = variable.trimmingCharacters(in: .whitespacesAndNewlines)
                let cleanLow = lower.trimmingCharacters(in: .whitespacesAndNewlines)
                let cleanUp = upper.trimmingCharacters(in: .whitespacesAndNewlines)
                result = try await client.computeRavenCalc(
                    RavenCalcRequest(
                        operation: operation,
                        expression: expr,
                        variable: cleanVar.isEmpty ? nil : cleanVar,
                        point: (operation == "limit" || operation == "series") ? point : nil,
                        lower: (operation == "integrate" && !cleanLow.isEmpty && !cleanUp.isEmpty) ? cleanLow : nil,
                        upper: (operation == "integrate" && !cleanLow.isEmpty && !cleanUp.isEmpty) ? cleanUp : nil,
                        at: parsedAt,
                        steps: showSteps && operation == "differentiate"
                    )
                )
            }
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
            ScrollView {
                VStack(alignment: .leading, spacing: SymonDesignTokens.Spacing.lg) {
                    VStack(alignment: .leading, spacing: SymonDesignTokens.Spacing.md) {
                        HStack {
                            Image(systemName: "function")
                                .foregroundStyle(Color.symonAccentEmerald)
                            Text("RavenCalc Symbolic Engine")
                                .font(.headline)
                                .foregroundStyle(Color.symonTextPrimary)
                            Spacer()
                            Text(model.operation.capitalized)
                                .font(.caption.monospaced())
                                .foregroundStyle(Color.symonTextSecondary)
                        }

                        Picker("Operation", selection: $model.operation) {
                            ForEach(RavenCalcViewModel.operations, id: \.self) { op in
                                Text(op.capitalized).tag(op)
                            }
                        }
                        .pickerStyle(.menu)
                        .tint(Color.symonAccentEmerald)

                        TextField("Expression (e.g. x**3 * sin(x))", text: $model.expression)
                            .font(.system(size: SymonDesignTokens.Typography.userBubbleSize, design: .monospaced))
                            .padding(SymonDesignTokens.Spacing.md)
                            .background(Color.symonSurfaceCode)
                            .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.md))
                            .foregroundStyle(Color.symonTextPrimary)

                        HStack(spacing: SymonDesignTokens.Spacing.sm) {
                            TextField("Var", text: $model.variable)
                                .frame(width: 72)
                                .padding(SymonDesignTokens.Spacing.sm)
                                .background(Color.symonSurfaceCode)
                                .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                                .foregroundStyle(Color.symonTextPrimary)

                            if model.operation == "integrate" {
                                TextField("Lower", text: $model.lower)
                                    .padding(SymonDesignTokens.Spacing.sm)
                                    .background(Color.symonSurfaceCode)
                                    .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                                TextField("Upper", text: $model.upper)
                                    .padding(SymonDesignTokens.Spacing.sm)
                                    .background(Color.symonSurfaceCode)
                                    .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                            } else if model.operation == "evaluate" {
                                TextField("at (e.g. x=2)", text: $model.atText)
                                    .padding(SymonDesignTokens.Spacing.sm)
                                    .background(Color.symonSurfaceCode)
                                    .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                            } else if model.operation == "limit" || model.operation == "series" {
                                TextField("Point", text: $model.point)
                                    .padding(SymonDesignTokens.Spacing.sm)
                                    .background(Color.symonSurfaceCode)
                                    .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                            }
                        }

                        if model.operation == "differentiate" {
                            Toggle("Include Derivation Steps", isOn: $model.showSteps)
                                .tint(Color.symonAccentEmerald)
                                .foregroundStyle(Color.symonTextSecondary)
                        } else if model.operation == "plot" {
                            Toggle("Overlay Derivative f'(x)", isOn: $model.includeDerivativeOverlay)
                                .tint(Color.symonAccentEmerald)
                                .foregroundStyle(Color.symonTextSecondary)
                        }

                        Button {
                            Task { await model.compute() }
                        } label: {
                            HStack {
                                Spacer()
                                Text(model.isWorking ? "Computing…" : (model.operation == "plot" ? "Plot Graph" : "Compute"))
                                    .fontWeight(.semibold)
                                Spacer()
                            }
                            .frame(minHeight: SymonDesignTokens.Spacing.touchTargetMin)
                            .background(Color.symonTextPrimary)
                            .foregroundStyle(Color.symonCanvas)
                            .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.md))
                        }
                        .disabled(model.isWorking)
                    }
                    .padding(SymonDesignTokens.Spacing.lg)
                    .background(Color.symonSurfaceElevated)
                    .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.lg))

                    if let err = model.errorText {
                        Text(err)
                            .font(.footnote)
                            .foregroundStyle(.red)
                            .padding(SymonDesignTokens.Spacing.md)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.symonSurfacePrimary)
                            .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.md))
                    }

                    if let res = model.result {
                        VStack(alignment: .leading, spacing: SymonDesignTokens.Spacing.sm) {
                            HStack {
                                Text("Exact Result")
                                    .font(.caption.uppercaseSmallCaps())
                                    .foregroundStyle(Color.symonTextSecondary)
                                Spacer()
                                if res.check?.passed == true {
                                    Text("Verified")
                                        .font(.caption2.bold())
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 3)
                                        .background(Color.symonBubbleUser)
                                        .foregroundStyle(Color.symonAccentEmerald)
                                        .clipShape(Capsule())
                                }
                            }
                            Text(res.result.text)
                                .font(.title3.monospaced().bold())
                                .foregroundStyle(Color.symonTextPrimary)
                            Text("LaTeX: \(res.result.latex)")
                                .font(.caption.monospaced())
                                .foregroundStyle(Color.symonTextSecondary)
                            if let note = res.note, !note.isEmpty {
                                Text(note)
                                    .font(.caption)
                                    .foregroundStyle(Color.symonTextTertiary)
                            }
                        }
                        .padding(SymonDesignTokens.Spacing.lg)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.symonSurfaceCode)
                        .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.lg))

                        if let rounds = res.derivation?.rounds, !rounds.isEmpty {
                            VStack(alignment: .leading, spacing: SymonDesignTokens.Spacing.sm) {
                                Text("Derivation Steps")
                                    .font(.subheadline.bold())
                                    .foregroundStyle(Color.symonTextPrimary)
                                ForEach(rounds, id: \.order) { round in
                                    ForEach(Array(round.steps.enumerated()), id: \.offset) { _, step in
                                        VStack(alignment: .leading, spacing: 3) {
                                            Text(step.rule)
                                                .font(.footnote.weight(.medium))
                                                .foregroundStyle(Color.symonTextPrimary)
                                            Text("\(step.at) -> \(step.gives)")
                                                .font(.caption.monospaced())
                                                .foregroundStyle(Color.symonTextSecondary)
                                        }
                                        .padding(SymonDesignTokens.Spacing.sm)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                        .background(Color.symonSurfaceCode)
                                        .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.sm))
                                    }
                                }
                            }
                            .padding(SymonDesignTokens.Spacing.lg)
                            .background(Color.symonSurfacePrimary)
                            .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.lg))
                        }
                    }

                    if let plot = model.plotResult, let primary = plot.series.first {
                        VStack(alignment: .leading, spacing: SymonDesignTokens.Spacing.sm) {
                            Text("Plot [\(plot.x_min, specifier: "%.1f"), \(plot.x_max, specifier: "%.1f")]")
                                .font(.subheadline.bold())
                                .foregroundStyle(Color.symonTextPrimary)
                            Canvas { ctx, size in
                                let dx = max(plot.x_max - plot.x_min, 1e-9)
                                let dy = max(plot.y_max - plot.y_min, 1e-9)
                                for s in plot.series {
                                    var path = Path()
                                    var started = false
                                    for pt in s.points {
                                        guard let pt, pt.count >= 2 else {
                                            started = false
                                            continue
                                        }
                                        let px = ((pt[0] - plot.x_min) / dx) * size.width
                                        let py = (1.0 - (pt[1] - plot.y_min) / dy) * size.height
                                        if !started {
                                            path.move(to: CGPoint(x: px, y: py))
                                            started = true
                                        } else {
                                            path.addLine(to: CGPoint(x: px, y: py))
                                        }
                                    }
                                    ctx.stroke(
                                        path,
                                        with: .color(s.role == "derivative" ? Color.symonLink : Color.symonAccentEmerald),
                                        lineWidth: 2
                                    )
                                }
                            }
                            .frame(height: 200)
                            .background(Color.symonSurfaceCode)
                            .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.md))
                            Text("\(primary.expression) (\(plot.series.count) curve\(plot.series.count == 1 ? "" : "s"))")
                                .font(.caption.monospaced())
                                .foregroundStyle(Color.symonTextSecondary)
                        }
                        .padding(SymonDesignTokens.Spacing.lg)
                        .background(Color.symonSurfacePrimary)
                        .clipShape(RoundedRectangle(cornerRadius: SymonDesignTokens.Radius.lg))
                    }
                }
                .padding(SymonDesignTokens.Spacing.lg)
            }
            .background(Color.symonCanvas)
            .preferredColorScheme(.dark)
            .navigationTitle("RavenCalc")
        }
    }
}
