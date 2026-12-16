// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public enum SharedChatURLParser {
    public static let defaultAllowedHosts: Set<String> = [
        "symoneural.com",
        "www.symoneural.com",
    ]

    public static func isValidShareId(_ raw: String) -> Bool {
        guard raw.count == 22 else { return false }
        for scalar in raw.unicodeScalars {
            let v = scalar.value
            let isUpper = v >= 65 && v <= 90
            let isLower = v >= 97 && v <= 122
            let isDigit = v >= 48 && v <= 57
            let isUrlSafe = v == 45 || v == 95 // '-' or '_'
            if !(isUpper || isLower || isDigit || isUrlSafe) {
                return false
            }
        }
        return true
    }

    /// Extract a 22-character shared chat ID from a Universal Link (`https://symoneural.com/share/<id>/`).
    /// Returns `nil` for any non-`/share/*` route, invalid ID, unexpected path segment, or disallowed host.
    public static func extractShareId(
        from url: URL,
        allowedHosts: Set<String> = defaultAllowedHosts,
        additionalHost: String? = nil
    ) -> String? {
        guard let scheme = url.scheme?.lowercased(), scheme == "https" || scheme == "http" else {
            return nil
        }
        guard let host = url.host?.lowercased(), !host.isEmpty else {
            return nil
        }

        var permitted = Set(allowedHosts.map { $0.lowercased() })
        if let extra = additionalHost,
           let extraURL = try? SymonEndpoints.normalizedBaseURL(from: extra),
           let extraHost = extraURL.host?.lowercased(),
           !extraHost.isEmpty {
            permitted.insert(extraHost)
        }
        guard permitted.contains(host) else {
            return nil
        }

        let segments = url.path
            .split(separator: "/", omittingEmptySubsequences: true)
            .map(String.init)
        guard segments.count == 2, segments[0] == "share" else {
            return nil
        }
        let shareId = segments[1]
        return isValidShareId(shareId) ? shareId : nil
    }
}

public struct SharedChatToolExecution: Codable, Sendable, Equatable, Identifiable {
    public let connectorLabel: String
    public let toolName: String
    public let status: String
    public let connectorState: String?
    public let readOnly: Bool?
    public let latencyMs: Double?

    public var id: String { "\(connectorLabel)::\(toolName)::\(status)::\(latencyMs ?? -1)" }

    enum CodingKeys: String, CodingKey {
        case connectorLabel = "connector_label"
        case toolName = "tool_name"
        case status
        case connectorState = "connector_state"
        case readOnly = "read_only"
        case latencyMs = "latency_ms"
    }
}

public struct SharedChatAppCardResult: Codable, Sendable, Equatable {
    public let text: String?
    public let latex: String?
}

public struct SharedChatAppCard: Codable, Sendable, Equatable, Identifiable {
    public let appId: String
    public let kind: String?
    public let title: String?
    public let result: SharedChatAppCardResult?

    public var id: String { "\(appId)::\(title ?? "")::\(result?.text ?? "")" }

    enum CodingKeys: String, CodingKey {
        case appId = "app_id"
        case kind
        case title
        case result
    }
}

public struct SharedChatMessage: Codable, Sendable, Equatable, Identifiable {
    public let role: String
    public let content: String
    public let meta: String?
    public let attachmentNote: String?
    public let appCards: [SharedChatAppCard]?
    public let toolExecutions: [SharedChatToolExecution]?

    public var id: String { "\(role)::\(content.prefix(40))::\(meta ?? "")" }

    enum CodingKeys: String, CodingKey {
        case role
        case content
        case meta
        case attachmentNote = "attachment_note"
        case appCards
        case toolExecutions
    }
}

public struct SharedChatDocument: Codable, Sendable, Equatable {
    public let id: String
    public let title: String
    public let createdAt: Double
    public let updatedAt: Double
    public let messages: [SharedChatMessage]

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case messages
    }
}

extension SymonAPIClient {
    /// Fetch a read-only public shared chat snapshot (`GET /api/public/chat-shares/<id>`).
    /// Intentionally omits `Authorization` and cookies to match the web client's `credentials: "omit"` boundary.
    public func fetchPublicSharedChat(id: String) async throws -> SharedChatDocument {
        guard SharedChatURLParser.isValidShareId(id) else {
            throw SymonClientError.invalidEndpoint("Invalid shared chat id: \(id)")
        }
        let targetURL = SymonEndpoints.resolvePathURL(baseURL: baseURL, path: "api/public/chat-shares/\(id)")
        var req = URLRequest(url: targetURL)
        req.httpMethod = "GET"
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        req.httpShouldHandleCookies = false

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: req)
        } catch {
            throw SymonClientError.transportError(error.localizedDescription)
        }
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            let msg = String(data: data, encoding: .utf8) ?? HTTPURLResponse.localizedString(forStatusCode: http.statusCode)
            throw SymonClientError.httpError(statusCode: http.statusCode, message: msg)
        }
        do {
            return try JSONDecoder().decode(SharedChatDocument.self, from: data)
        } catch {
            throw SymonClientError.decodingError(error.localizedDescription)
        }
    }
}
