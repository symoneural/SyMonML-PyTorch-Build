// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import Observation
@_exported import SymonKit

public enum BackendChoice: String, CaseIterable, Identifiable, Sendable {
    case auto
    case onDevice
    case remote

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .auto: return "Auto"
        case .onDevice: return "On-Device"
        case .remote: return "SymonStack"
        }
    }
}

public struct Message: Identifiable, Codable, Sendable, Equatable {
    public let id: UUID
    public let role: ChatMessageRole
    public var text: String
    public var reasoningText: String
    public var artifactURL: String?
    public var mode: StudioMode?
    public var reasoningEffort: ReasoningEffort?
    public var streaming: Bool
    public let createdAt: Date

    public init(
        id: UUID = UUID(),
        role: ChatMessageRole,
        text: String,
        reasoningText: String = "",
        artifactURL: String? = nil,
        mode: StudioMode? = nil,
        reasoningEffort: ReasoningEffort? = nil,
        streaming: Bool = false,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.role = role
        self.text = text
        self.reasoningText = reasoningText
        self.artifactURL = artifactURL
        self.mode = mode
        self.reasoningEffort = reasoningEffort
        self.streaming = streaming
        self.createdAt = createdAt
    }
}

public struct SymonConversation: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public var title: String
    public var messages: [Message]
    public var updatedAt: Date

    public init(
        id: String = UUID().uuidString,
        title: String = "New Conversation",
        messages: [Message] = [],
        updatedAt: Date = Date()
    ) {
        self.id = id
        self.title = title
        self.messages = messages
        self.updatedAt = updatedAt
    }
}

@MainActor
@Observable
public final class ChatModel {
    public var draft: String = ""
    public var messages: [Message] = []
    public var errorText: String? = nil
    public var isWorking: Bool = false
    public var choice: BackendChoice = .remote
    public var host: String = "https://symoneural.com"
    public var instructions: String = "You are Symon, a first-party assistant running on SymonSaysLLC hardware."
    public var modelID: String = "symon"
    public var bearerToken: String? = nil
    public var reasoningEnabled: Bool = true
    public var reasoningEffort: ReasoningEffort = .moderate
    public var studioMode: StudioMode = .chat
    public var openMcpEnabled: Bool = true
    public var privacyMode: McpPrivacyMode = .anonymous
    public var lastUsage: ChatUsageSummary? = nil

    public init(
        host: String = "https://symoneural.com",
        modelID: String = "symon",
        bearerToken: String? = nil
    ) {
        self.host = host
        self.modelID = modelID
        self.bearerToken = bearerToken
    }

    public var activeBackendLabel: String {
        switch choice {
        case .auto:
            return "SymonStack (\(normalizedHostPreview))"
        case .onDevice:
            return "On-Device (Unavailable on current SDK -> SymonStack)"
        case .remote:
            return normalizedHostPreview
        }
    }

    private var normalizedHostPreview: String {
        (try? SymonEndpoints.normalizedBaseURL(from: host).absoluteString) ?? host
    }

    public func reset() {
        draft = ""
        messages.removeAll()
        errorText = nil
        isWorking = false
        lastUsage = nil
    }

    public func send() async {
        let trimmed = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isWorking else { return }

        errorText = nil
        isWorking = true
        draft = ""
        lastUsage = nil

        let currentMode = studioMode
        let currentEffort: ReasoningEffort = reasoningEnabled ? reasoningEffort : .off
        messages.append(Message(role: .user, text: trimmed, mode: currentMode, reasoningEffort: currentEffort, streaming: false))
        let assistantMessageID = UUID()
        messages.append(
            Message(
                id: assistantMessageID,
                role: .assistant,
                text: "",
                reasoningText: "",
                mode: currentMode,
                reasoningEffort: currentEffort,
                streaming: true
            )
        )

        defer {
            if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                messages[idx].streaming = false
            }
            isWorking = false
        }

        do {
            let client = try SymonAPIClient(host: host, bearerToken: bearerToken)
            if currentMode == .image {
                let img = try await client.generateImage(prompt: trimmed, size: 768, steps: 8)
                if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                    messages[idx].text = "Generated image (`\(img.width ?? 768)×\(img.height ?? 768)` · \(img.tokensCharged ?? 500) tokens)."
                    messages[idx].artifactURL = SymonEndpoints.normalizedPathURL(host: host, path: img.url)?.absoluteString
                }
                return
            }
            if currentMode == .sigil {
                let sig = try await client.renderSigil(prompt: trimmed, key: "green", size: 512, steps: 4)
                if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                    messages[idx].text = "Generated transparent sticker (`512×512`)."
                    messages[idx].artifactURL = SymonEndpoints.normalizedPathURL(host: host, path: sig.url)?.absoluteString
                }
                return
            }

            var apiMessages: [ChatCompletionMessage] = []
            var sysParts: [String] = []
            let sysPrompt = instructions.trimmingCharacters(in: .whitespacesAndNewlines)
            if !sysPrompt.isEmpty { sysParts.append(sysPrompt) }
            if currentMode == .code {
                sysParts.append("Focus on concise, idiomatic, production-ready code.")
            }
            if !sysParts.isEmpty {
                apiMessages.append(ChatCompletionMessage(role: .system, content: sysParts.joined(separator: " ")))
            }
            for item in messages where item.id != assistantMessageID && !item.text.isEmpty {
                apiMessages.append(ChatCompletionMessage(role: item.role, content: item.text))
            }

            var receivedAnyToken = false
            for try await ev in client.streamRichChatCompletion(
                model: modelID,
                messages: apiMessages,
                reasoning: reasoningEnabled,
                reasoningEffort: currentEffort,
                openMcpEnabled: openMcpEnabled,
                privacyMode: privacyMode,
                studioMode: currentMode.rawValue
            ) {
                guard let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) else { continue }
                switch ev {
                case .content(let token):
                    receivedAnyToken = true
                    messages[idx].text += token
                case .reasoning(let thought):
                    receivedAnyToken = true
                    messages[idx].reasoningText += thought
                case .usage(let u):
                    lastUsage = u
                case .done, .ignored:
                    break
                }
            }
            if !receivedAnyToken {
                let fallback = try await client.chatCompletion(model: modelID, messages: apiMessages)
                if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                    messages[idx].text = fallback
                }
            }
        } catch {
            if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }),
               messages[idx].text.isEmpty && messages[idx].reasoningText.isEmpty {
                messages.remove(at: idx)
            }
            errorText = String(describing: error)
        }
    }
}
