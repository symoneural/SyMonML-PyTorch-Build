// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum ChatMessageRole: String, Codable, Sendable {
    case system
    case user
    case assistant
}

public struct ChatCompletionMessage: Codable, Sendable, Equatable {
    public let role: ChatMessageRole
    public let content: String

    public init(role: ChatMessageRole, content: String) {
        self.role = role
        self.content = content
    }
}

public struct ChatCompletionRequest: Codable, Sendable, Equatable {
    public let model: String
    public let messages: [ChatCompletionMessage]
    public let temperature: Double
    public let maxTokens: Int?
    public let stream: Bool
    public let reasoning: Bool?
    public let reasoningEffort: String?
    public let openMcpEnabled: Bool?
    public let privacyMode: String?
    public let studioMode: String?

    enum CodingKeys: String, CodingKey {
        case model
        case messages
        case temperature
        case maxTokens = "max_tokens"
        case stream
        case reasoning
        case reasoningEffort = "reasoning_effort"
        case openMcpEnabled = "open_mcp_enabled"
        case privacyMode = "privacy_mode"
        case studioMode = "studio_mode"
    }

    public init(
        model: String = "symon",
        messages: [ChatCompletionMessage],
        temperature: Double = 0.2,
        maxTokens: Int? = 512,
        stream: Bool = false,
        reasoning: Bool? = nil,
        reasoningEffort: String? = nil,
        openMcpEnabled: Bool? = nil,
        privacyMode: String? = nil,
        studioMode: String? = nil
    ) {
        self.model = model
        self.messages = messages
        self.temperature = temperature
        self.maxTokens = maxTokens
        self.stream = stream
        self.reasoning = reasoning
        self.reasoningEffort = reasoningEffort
        self.openMcpEnabled = openMcpEnabled
        self.privacyMode = privacyMode
        self.studioMode = studioMode
    }
}

public struct SymonModelDescriptor: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let object: String?
    public let ownedBy: String?

    enum CodingKeys: String, CodingKey {
        case id
        case object
        case ownedBy = "owned_by"
    }
}

public struct SymonModelsResponse: Codable, Sendable, Equatable {
    public let object: String?
    public let data: [SymonModelDescriptor]
}

public struct ChatCompletionResponse: Codable, Sendable, Equatable {
    public struct Choice: Codable, Sendable, Equatable {
        public let index: Int?
        public let message: ChatCompletionMessage?
        public let text: String?
        public let finishReason: String?

        enum CodingKeys: String, CodingKey {
            case index
            case message
            case text
            case finishReason = "finish_reason"
        }
    }

    public let id: String?
    public let model: String?
    public let choices: [Choice]
}

public struct SSEDeltaChunk: Codable, Sendable, Equatable {
    public struct Choice: Codable, Sendable, Equatable {
        public struct Delta: Codable, Sendable, Equatable {
            public let role: String?
            public let content: String?
            public let reasoningContent: String?

            enum CodingKeys: String, CodingKey {
                case role, content
                case reasoningContent = "reasoning_content"
            }
        }

        public let index: Int?
        public let delta: Delta?
        public let text: String?
        public let finishReason: String?

        enum CodingKeys: String, CodingKey {
            case index
            case delta
            case text
            case finishReason = "finish_reason"
        }
    }

    public let choices: [Choice]
    public let usage: ChatUsageSummary?
}

public enum SSEDeltaParser {
    public enum Event: Sendable, Equatable {
        case delta(String)
        case done
        case ignored
    }

    public enum RichEvent: Sendable, Equatable {
        case content(String)
        case reasoning(String)
        case usage(ChatUsageSummary)
        case done
        case ignored
    }

    public static func parseLine(_ line: String) -> Event {
        switch parseRichLine(line) {
        case .content(let token): return .delta(token)
        case .done: return .done
        case .reasoning, .usage, .ignored: return .ignored
        }
    }

    public static func parseRichLine(_ line: String) -> RichEvent {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.hasPrefix("data:") else { return .ignored }
        let payload = trimmed.dropFirst(5).trimmingCharacters(in: .whitespaces)
        if payload == "[DONE]" { return .done }
        guard let data = payload.data(using: .utf8),
              let chunk = try? JSONDecoder().decode(SSEDeltaChunk.self, from: data) else {
            return .ignored
        }
        if let usage = chunk.usage {
            return .usage(usage)
        }
        guard let first = chunk.choices.first else { return .ignored }
        if let reasoning = first.delta?.reasoningContent, !reasoning.isEmpty {
            return .reasoning(reasoning)
        }
        if let content = first.delta?.content, !content.isEmpty {
            return .content(content)
        }
        if let text = first.text, !text.isEmpty {
            return .content(text)
        }
        return .ignored
    }
}

public struct RavenCalcRequest: Codable, Sendable, Equatable {
    public let operation: String
    public let expression: String
    public let variable: String?
    public let point: String?
    public let direction: String?
    public let order: Int?
    public let lower: String?
    public let upper: String?
    public let at: [String: String]?
    public let digits: Int?
    public let steps: Bool

    public init(
        operation: String,
        expression: String,
        variable: String? = "x",
        point: String? = nil,
        direction: String? = nil,
        order: Int? = nil,
        lower: String? = nil,
        upper: String? = nil,
        at: [String: String]? = nil,
        digits: Int? = nil,
        steps: Bool = true
    ) {
        self.operation = operation
        self.expression = expression
        self.variable = variable
        self.point = point
        self.direction = direction
        self.order = order
        self.lower = lower
        self.upper = upper
        self.at = at
        self.digits = digits
        self.steps = steps
    }
}

public struct RavenCalcCheck: Codable, Sendable, Equatable {
    public let performed: Bool
    public let passed: Bool?
    public let how: String?
}

public struct RavenCalcPlotRequest: Codable, Sendable, Equatable {
    public let expression: String
    public let variable: String
    public let x_min: Double
    public let x_max: Double
    public let samples: Int
    public let include_derivative: Bool

    public init(
        expression: String,
        variable: String = "x",
        x_min: Double = -10.0,
        x_max: Double = 10.0,
        samples: Int = 160,
        include_derivative: Bool = false
    ) {
        self.expression = expression
        self.variable = variable
        self.x_min = x_min
        self.x_max = x_max
        self.samples = samples
        self.include_derivative = include_derivative
    }
}

public struct RavenCalcPlotSeries: Codable, Sendable, Equatable {
    public let label: String
    public let role: String
    public let expression: String
    public let latex: String
    public let points: [[Double]?]
    public let y_intercept: Double?
    public let approx_zeros: [Double]?
}

public struct RavenCalcPlotResponse: Codable, Sendable, Equatable {
    public let schema: String?
    public let ok: Bool
    public let variable: String
    public let x_min: Double
    public let x_max: Double
    public let y_min: Double
    public let y_max: Double
    public let series: [RavenCalcPlotSeries]
    public let engine: String?
}

public struct RavenCalcRendered: Codable, Sendable, Equatable {
    public let text: String
    public let latex: String
    public let tree: String
}

public struct RavenCalcStep: Codable, Sendable, Equatable {
    public let rule: String
    public let at: String
    public let gives: String
}

public struct RavenCalcRound: Codable, Sendable, Equatable {
    public let order: Int
    public let of: String
    public let result: String
    public let steps: [RavenCalcStep]
}

public struct RavenCalcDerivation: Codable, Sendable, Equatable {
    public let variable: String
    public let rounds: [RavenCalcRound]
    public let truncated: Bool
    public let note: String
}

public struct RavenCalcResponse: Codable, Sendable, Equatable {
    public let schema: String?
    public let ok: Bool
    public let input: RavenCalcRendered?
    public let result: RavenCalcRendered
    public let exact: Bool
    public let check: RavenCalcCheck?
    public let note: String?
    public let engine: String?
    public let derivation: RavenCalcDerivation?
}

public struct AppUnitSummary: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let name: String?
    public let label: String?
    public let state: String?
    public let ready: Bool?
    public let bus: String?
    public let detail: String?
    public let prefix: String?
    public let operations: [String]?

    public var displayName: String {
        label ?? name ?? id
    }
}

public struct AppsCatalogResponse: Codable, Sendable, Equatable {
    public let ok: Bool
    public let schema: Int
    public let count: Int
    public let units: [AppUnitSummary]
}

public struct SigilsStateSummary: Codable, Sendable, Equatable {
    public let schema: String
    public let installed: Bool
    public let surface: String
    public let busy: Bool
    public let keys: [String]
}
