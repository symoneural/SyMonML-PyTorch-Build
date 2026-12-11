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
    public var streaming: Bool
    public let createdAt: Date

    public init(
        id: UUID = UUID(),
        role: ChatMessageRole,
        text: String,
        streaming: Bool = false,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.role = role
        self.text = text
        self.streaming = streaming
        self.createdAt = createdAt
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
    }

    public func send() async {
        let trimmed = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isWorking else { return }

        errorText = nil
        isWorking = true
        draft = ""

        messages.append(Message(role: .user, text: trimmed, streaming: false))
        let assistantMessageID = UUID()
        messages.append(Message(id: assistantMessageID, role: .assistant, text: "", streaming: true))

        defer {
            if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                messages[idx].streaming = false
            }
            isWorking = false
        }

        do {
            let client = try SymonAPIClient(host: host, bearerToken: bearerToken)
            var apiMessages: [ChatCompletionMessage] = []
            let sysPrompt = instructions.trimmingCharacters(in: .whitespacesAndNewlines)
            if !sysPrompt.isEmpty {
                apiMessages.append(ChatCompletionMessage(role: .system, content: sysPrompt))
            }
            for item in messages where item.id != assistantMessageID {
                apiMessages.append(ChatCompletionMessage(role: item.role, content: item.text))
            }

            var receivedAnyToken = false
            for try await token in client.streamChatCompletion(model: modelID, messages: apiMessages) {
                receivedAnyToken = true
                if let idx = messages.firstIndex(where: { $0.id == assistantMessageID }) {
                    messages[idx].text += token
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
               messages[idx].text.isEmpty {
                messages.remove(at: idx)
            }
            errorText = String(describing: error)
        }
    }
}
