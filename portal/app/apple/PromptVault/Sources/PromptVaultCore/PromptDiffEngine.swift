// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum DiffKind: String, Sendable, Equatable {
    case unchanged
    case added
    case removed
}

public struct DiffLine: Identifiable, Sendable, Equatable {
    public let id: Int
    public let kind: DiffKind
    public let text: String
    public let originalLineNumber: Int?
    public let revisedLineNumber: Int?

    public init(
        id: Int,
        kind: DiffKind,
        text: String,
        originalLineNumber: Int?,
        revisedLineNumber: Int?
    ) {
        self.id = id
        self.kind = kind
        self.text = text
        self.originalLineNumber = originalLineNumber
        self.revisedLineNumber = revisedLineNumber
    }

    public var prefixSymbol: String {
        switch kind {
        case .unchanged: return " "
        case .added: return "+"
        case .removed: return "-"
        }
    }
}

public struct ModelDiffDelta: Identifiable, Sendable, Equatable {
    public var id: String { model.id }
    public let model: ModelPricingSpec
    public let originalTokens: Int
    public let revisedTokens: Int
    public let tokenDelta: Int
    public let inputCostDeltaUSD: Double

    public init(model: ModelPricingSpec, originalTokens: Int, revisedTokens: Int) {
        self.model = model
        self.originalTokens = originalTokens
        self.revisedTokens = revisedTokens
        self.tokenDelta = revisedTokens - originalTokens
        self.inputCostDeltaUSD = (Double(self.tokenDelta) / 1_000_000.0) * model.inputUSDPerMillion
    }
}

public struct PromptDiffReport: Sendable, Equatable {
    public let lines: [DiffLine]
    public let addedCount: Int
    public let removedCount: Int
    public let unchangedCount: Int
    public let modelDeltas: [ModelDiffDelta]

    public init(
        lines: [DiffLine],
        addedCount: Int,
        removedCount: Int,
        unchangedCount: Int,
        modelDeltas: [ModelDiffDelta]
    ) {
        self.lines = lines
        self.addedCount = addedCount
        self.removedCount = removedCount
        self.unchangedCount = unchangedCount
        self.modelDeltas = modelDeltas
    }
}

/// Deterministic offline LCS line-diff and token/cost delta engine.
public enum PromptDiffEngine {
    public static func diff(
        original: String,
        revised: String,
        catalog: [ModelPricingSpec] = TokenCostEngine.defaultCatalog
    ) -> PromptDiffReport {
        let a = splitLines(original)
        let b = splitLines(revised)
        let m = a.count
        let n = b.count

        // Build LCS dynamic programming table.
        var dp = Array(repeating: Array(repeating: 0, count: n + 1), count: m + 1)
        if m > 0 && n > 0 {
            for i in stride(from: m - 1, through: 0, by: -1) {
                for j in stride(from: n - 1, through: 0, by: -1) {
                    if a[i] == b[j] {
                        dp[i][j] = dp[i + 1][j + 1] + 1
                    } else {
                        dp[i][j] = max(dp[i + 1][j], dp[i][j + 1])
                    }
                }
            }
        }

        var lines: [DiffLine] = []
        var i = 0
        var j = 0
        var nextID = 0
        var added = 0
        var removed = 0
        var unchanged = 0

        while i < m && j < n {
            if a[i] == b[j] {
                lines.append(
                    DiffLine(
                        id: nextID,
                        kind: .unchanged,
                        text: a[i],
                        originalLineNumber: i + 1,
                        revisedLineNumber: j + 1
                    )
                )
                i += 1
                j += 1
                unchanged += 1
            } else if dp[i + 1][j] >= dp[i][j + 1] {
                lines.append(
                    DiffLine(
                        id: nextID,
                        kind: .removed,
                        text: a[i],
                        originalLineNumber: i + 1,
                        revisedLineNumber: nil
                    )
                )
                i += 1
                removed += 1
            } else {
                lines.append(
                    DiffLine(
                        id: nextID,
                        kind: .added,
                        text: b[j],
                        originalLineNumber: nil,
                        revisedLineNumber: j + 1
                    )
                )
                j += 1
                added += 1
            }
            nextID += 1
        }

        while i < m {
            lines.append(
                DiffLine(
                    id: nextID,
                    kind: .removed,
                    text: a[i],
                    originalLineNumber: i + 1,
                    revisedLineNumber: nil
                )
            )
            i += 1
            removed += 1
            nextID += 1
        }

        while j < n {
            lines.append(
                DiffLine(
                    id: nextID,
                    kind: .added,
                    text: b[j],
                    originalLineNumber: nil,
                    revisedLineNumber: j + 1
                )
            )
            j += 1
            added += 1
            nextID += 1
        }

        let deltas = catalog.map { spec in
            ModelDiffDelta(
                model: spec,
                originalTokens: TokenCostEngine.estimateTokens(for: original, family: spec.tokenizer),
                revisedTokens: TokenCostEngine.estimateTokens(for: revised, family: spec.tokenizer)
            )
        }

        return PromptDiffReport(
            lines: lines,
            addedCount: added,
            removedCount: removed,
            unchangedCount: unchanged,
            modelDeltas: deltas
        )
    }

    private static func splitLines(_ text: String) -> [String] {
        guard !text.isEmpty else { return [] }
        return text
            .replacingOccurrences(of: "\r\n", with: "\n")
            .split(separator: "\n", omittingEmptySubsequences: false)
            .map(String.init)
    }
}
