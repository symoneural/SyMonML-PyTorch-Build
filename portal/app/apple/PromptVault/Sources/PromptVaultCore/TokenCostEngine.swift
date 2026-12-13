// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

/// Tokenizer family multiplier for deterministic offline BPE approximation.
public enum TokenizerFamily: String, CaseIterable, Codable, Sendable, Identifiable {
    case symonQwen = "Symon / Qwen"
    case openaiO200k = "OpenAI o200k"
    case claudeBPE = "Anthropic Claude"
    case geminiSentencePiece = "Gemini SentencePiece"

    public var id: String { rawValue }

    /// Approximate characters-per-token baseline for English prose.
    public var proseCharsPerToken: Double {
        switch self {
        case .symonQwen: return 3.85
        case .openaiO200k: return 4.10
        case .claudeBPE: return 3.70
        case .geminiSentencePiece: return 4.00
        }
    }

    /// Approximate characters-per-token baseline for code/JSON/punctuation-heavy text.
    public var codeCharsPerToken: Double {
        switch self {
        case .symonQwen: return 2.95
        case .openaiO200k: return 3.20
        case .claudeBPE: return 2.85
        case .geminiSentencePiece: return 3.05
        }
    }
}

public enum ModelProvider: String, CaseIterable, Codable, Sendable {
    case symon = "Symon"
    case anthropic = "Anthropic"
    case openai = "OpenAI"
    case google = "Google"
}

public struct ModelPricingSpec: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public let displayName: String
    public let provider: ModelProvider
    public let tokenizer: TokenizerFamily
    public let inputUSDPerMillion: Double
    public let outputUSDPerMillion: Double
    public let contextWindowTokens: Int
    public let isStrictLocal: Bool

    public init(
        id: String,
        displayName: String,
        provider: ModelProvider,
        tokenizer: TokenizerFamily,
        inputUSDPerMillion: Double,
        outputUSDPerMillion: Double,
        contextWindowTokens: Int,
        isStrictLocal: Bool = false
    ) {
        self.id = id
        self.displayName = displayName
        self.provider = provider
        self.tokenizer = tokenizer
        self.inputUSDPerMillion = inputUSDPerMillion
        self.outputUSDPerMillion = outputUSDPerMillion
        self.contextWindowTokens = contextWindowTokens
        self.isStrictLocal = isStrictLocal
    }
}

public struct ModelCostEstimate: Identifiable, Sendable, Equatable {
    public var id: String { model.id }
    public let model: ModelPricingSpec
    public let systemTokens: Int
    public let userTokens: Int
    public let inputTokens: Int
    public let expectedOutputTokens: Int
    public let totalTokens: Int
    public let contextUtilization: Double
    public let exceedsContextWindow: Bool
    public let inputCostUSD: Double
    public let outputCostUSD: Double
    public let totalRunCostUSD: Double
    public let batchRuns: Int
    public let batchTotalCostUSD: Double

    public init(
        model: ModelPricingSpec,
        systemTokens: Int,
        userTokens: Int,
        expectedOutputTokens: Int,
        batchRuns: Int
    ) {
        self.model = model
        self.systemTokens = systemTokens
        self.userTokens = userTokens
        self.inputTokens = systemTokens + userTokens
        self.expectedOutputTokens = max(0, expectedOutputTokens)
        self.totalTokens = self.inputTokens + self.expectedOutputTokens
        self.contextUtilization = model.contextWindowTokens > 0
            ? Double(self.totalTokens) / Double(model.contextWindowTokens)
            : 0
        self.exceedsContextWindow = self.totalTokens > model.contextWindowTokens
        self.inputCostUSD = (Double(self.inputTokens) / 1_000_000.0) * model.inputUSDPerMillion
        self.outputCostUSD = (Double(self.expectedOutputTokens) / 1_000_000.0) * model.outputUSDPerMillion
        self.totalRunCostUSD = self.inputCostUSD + self.outputCostUSD
        let clampedBatch = max(1, batchRuns)
        self.batchRuns = clampedBatch
        self.batchTotalCostUSD = self.totalRunCostUSD * Double(clampedBatch)
    }
}

public enum TokenCostEngine {
    /// Offline catalog covering Symon 27B (Strict-Local & Cloud Eval) plus Frontier models.
    public static let defaultCatalog: [ModelPricingSpec] = [
        ModelPricingSpec(
            id: "symon-27b-local",
            displayName: "Symon 27B (Strict-Local)",
            provider: .symon,
            tokenizer: .symonQwen,
            inputUSDPerMillion: 0.00,
            outputUSDPerMillion: 0.00,
            contextWindowTokens: 131_072,
            isStrictLocal: true
        ),
        ModelPricingSpec(
            id: "symon-27b-eval",
            displayName: "Symon 27B (Cloud Eval)",
            provider: .symon,
            tokenizer: .symonQwen,
            inputUSDPerMillion: 0.35,
            outputUSDPerMillion: 0.90,
            contextWindowTokens: 131_072,
            isStrictLocal: false
        ),
        ModelPricingSpec(
            id: "claude-3-7-sonnet",
            displayName: "Claude 3.7 Sonnet",
            provider: .anthropic,
            tokenizer: .claudeBPE,
            inputUSDPerMillion: 3.00,
            outputUSDPerMillion: 15.00,
            contextWindowTokens: 200_000
        ),
        ModelPricingSpec(
            id: "claude-3-5-haiku",
            displayName: "Claude 3.5 Haiku",
            provider: .anthropic,
            tokenizer: .claudeBPE,
            inputUSDPerMillion: 0.80,
            outputUSDPerMillion: 4.00,
            contextWindowTokens: 200_000
        ),
        ModelPricingSpec(
            id: "gpt-4-1",
            displayName: "GPT-4.1",
            provider: .openai,
            tokenizer: .openaiO200k,
            inputUSDPerMillion: 2.00,
            outputUSDPerMillion: 8.00,
            contextWindowTokens: 1_047_576
        ),
        ModelPricingSpec(
            id: "gpt-4-1-mini",
            displayName: "GPT-4.1 mini",
            provider: .openai,
            tokenizer: .openaiO200k,
            inputUSDPerMillion: 0.40,
            outputUSDPerMillion: 1.60,
            contextWindowTokens: 1_047_576
        ),
        ModelPricingSpec(
            id: "o3-mini",
            displayName: "o3-mini",
            provider: .openai,
            tokenizer: .openaiO200k,
            inputUSDPerMillion: 1.10,
            outputUSDPerMillion: 4.40,
            contextWindowTokens: 200_000
        ),
        ModelPricingSpec(
            id: "gemini-2-5-pro",
            displayName: "Gemini 2.5 Pro",
            provider: .google,
            tokenizer: .geminiSentencePiece,
            inputUSDPerMillion: 1.25,
            outputUSDPerMillion: 10.00,
            contextWindowTokens: 1_048_576
        ),
        ModelPricingSpec(
            id: "gemini-2-5-flash",
            displayName: "Gemini 2.5 Flash",
            provider: .google,
            tokenizer: .geminiSentencePiece,
            inputUSDPerMillion: 0.15,
            outputUSDPerMillion: 0.60,
            contextWindowTokens: 1_048_576
        ),
    ]

    /// Deterministic offline token estimator accounting for prose, code punctuation, digits, and non-ASCII scalars.
    public static func estimateTokens(for text: String, family: TokenizerFamily = .symonQwen) -> Int {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return 0 }

        var asciiLetters = 0
        var symbolsAndDigits = 0
        var nonASCIIScalars = 0
        var whitespaceRuns = 0
        var inWhitespace = false

        for scalar in text.unicodeScalars {
            if CharacterSet.whitespacesAndNewlines.contains(scalar) {
                if !inWhitespace {
                    whitespaceRuns += 1
                    inWhitespace = true
                }
            } else {
                inWhitespace = false
                if scalar.isASCII {
                    if (scalar.value >= 65 && scalar.value <= 90) || (scalar.value >= 97 && scalar.value <= 122) {
                        asciiLetters += 1
                    } else {
                        symbolsAndDigits += 1
                    }
                } else {
                    nonASCIIScalars += 1
                }
            }
        }

        let totalVisible = max(1, asciiLetters + symbolsAndDigits + nonASCIIScalars)
        let codeDensity = min(1.0, Double(symbolsAndDigits) / Double(totalVisible) * 2.5)
        let charsPerToken = family.proseCharsPerToken * (1.0 - codeDensity) + family.codeCharsPerToken * codeDensity

        let asciiContribution = Double(asciiLetters + symbolsAndDigits + whitespaceRuns) / charsPerToken
        // Non-ASCII characters (CJK, emoji, accented scripts) typically expand to ~1.25 tokens per scalar.
        let unicodeContribution = Double(nonASCIIScalars) * 1.25

        return max(1, Int(ceil(asciiContribution + unicodeContribution)))
    }

    /// Computes a full offline cost matrix across all configured Frontier + Symon models.
    public static func costMatrix(
        systemPrompt: String,
        userPrompt: String,
        expectedOutputTokens: Int = 512,
        batchRuns: Int = 1,
        catalog: [ModelPricingSpec] = defaultCatalog
    ) -> [ModelCostEstimate] {
        // Account for standard chat-template framing overhead (~8 tokens per populated message role).
        let systemOverhead = systemPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0 : 8
        let userOverhead = userPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0 : 8

        return catalog.map { spec in
            let sysToks = estimateTokens(for: systemPrompt, family: spec.tokenizer) + systemOverhead
            let usrToks = estimateTokens(for: userPrompt, family: spec.tokenizer) + userOverhead
            return ModelCostEstimate(
                model: spec,
                systemTokens: sysToks,
                userTokens: usrToks,
                expectedOutputTokens: expectedOutputTokens,
                batchRuns: batchRuns
            )
        }
    }

    public static func formatUSD(_ value: Double) -> String {
        if value == 0 {
            return "$0.0000"
        }
        if value < 0.01 {
            return String(format: "$%.5f", value)
        }
        if value < 1.0 {
            return String(format: "$%.4f", value)
        }
        return String(format: "$%.2f", value)
    }

    /// Exports a cost matrix as a Markdown table suitable for engineering RFCs or Share Sheet.
    public static func exportMatrixMarkdown(_ estimates: [ModelCostEstimate]) -> String {
        var lines: [String] = [
            "# PromptVault Offline Token & Cost Matrix",
            "",
            "| Model | Provider | Input Tok | Output Tok | Total Tok | Ctx % | Per Run | Batch Total |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
        for row in estimates {
            let pct = String(format: "%.2f%%", row.contextUtilization * 100.0)
            lines.append(
                "| \(row.model.displayName) | \(row.model.provider.rawValue) | \(row.inputTokens) | \(row.expectedOutputTokens) | \(row.totalTokens) | \(pct) | \(formatUSD(row.totalRunCostUSD)) | \(formatUSD(row.batchTotalCostUSD)) (\(row.batchRuns)x) |"
            )
        }
        return lines.joined(separator: "\n")
    }
}

/// Offline sensitive-data leak detector to prevent accidental credential/PII leakage before sharing or evaluation.
public struct SecretLeakFinding: Identifiable, Sendable, Equatable {
    public let id: String
    public let category: String
    public let preview: String
    public let rangeStart: Int
    public let rangeLength: Int

    public init(id: String = UUID().uuidString, category: String, preview: String, rangeStart: Int, rangeLength: Int) {
        self.id = id
        self.category = category
        self.preview = preview
        self.rangeStart = rangeStart
        self.rangeLength = rangeLength
    }
}

public enum SecretLeakScanner {
    private struct Rule: Sendable {
        let category: String
        let pattern: String
        let placeholder: String
    }

    private static let rules: [Rule] = [
        Rule(category: "Private Key Block", pattern: #"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"#, placeholder: "[REDACTED_PRIVATE_KEY]"),
        Rule(category: "OpenAI / Anthropic API Key", pattern: #"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}\b"#, placeholder: "[REDACTED_API_KEY]"),
        Rule(category: "GitHub Token", pattern: #"\bgh[pousr]_[A-Za-z0-9]{20,}\b"#, placeholder: "[REDACTED_GITHUB_TOKEN]"),
        Rule(category: "AWS Access Key", pattern: #"\bAKIA[0-9A-Z]{16}\b"#, placeholder: "[REDACTED_AWS_KEY]"),
        Rule(category: "Google API Key", pattern: #"\bAIza[0-9A-Za-z_-]{30,}\b"#, placeholder: "[REDACTED_GOOGLE_KEY]"),
        Rule(category: "Bearer Token", pattern: #"(?i)\bBearer\s+[A-Za-z0-9._-]{16,}"#, placeholder: "Bearer [REDACTED_TOKEN]"),
        Rule(category: "SSN Pattern", pattern: #"\b\d{3}-\d{2}-\d{4}\b"#, placeholder: "[REDACTED_SSN]"),
        Rule(category: "Email Address", pattern: #"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"#, placeholder: "[REDACTED_EMAIL]"),
    ]

    public static func scan(_ text: String) -> [SecretLeakFinding] {
        guard !text.isEmpty else { return [] }
        let nsText = text as NSString
        let fullRange = NSRange(location: 0, length: nsText.length)
        var findings: [SecretLeakFinding] = []

        for rule in rules {
            guard let regex = try? NSRegularExpression(pattern: rule.pattern, options: []) else { continue }
            for match in regex.matches(in: text, options: [], range: fullRange) {
                let raw = nsText.substring(with: match.range)
                let preview: String
                if raw.count > 10 {
                    preview = "\(raw.prefix(4))…\(raw.suffix(3))"
                } else {
                    preview = "[MATCH]"
                }
                findings.append(
                    SecretLeakFinding(
                        category: rule.category,
                        preview: preview,
                        rangeStart: match.range.location,
                        rangeLength: match.range.length
                    )
                )
            }
        }
        return findings.sorted { $0.rangeStart < $1.rangeStart }
    }

    public static func redact(_ text: String) -> String {
        var result = text
        for rule in rules {
            guard let regex = try? NSRegularExpression(pattern: rule.pattern, options: []) else { continue }
            let range = NSRange(location: 0, length: (result as NSString).length)
            result = regex.stringByReplacingMatches(in: result, options: [], range: range, withTemplate: rule.placeholder)
        }
        return result
    }
}
