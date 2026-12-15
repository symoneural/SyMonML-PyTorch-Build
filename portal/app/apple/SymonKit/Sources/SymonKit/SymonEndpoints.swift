// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum SymonClientError: Error, Sendable, Equatable, CustomStringConvertible {
    case invalidEndpoint(String)
    case httpError(statusCode: Int, message: String)
    case decodingError(String)
    case transportError(String)

    public var description: String {
        switch self {
        case .invalidEndpoint(let value):
            return "Invalid SymonStack endpoint: \(value)"
        case .httpError(let statusCode, let message):
            return "HTTP \(statusCode): \(message)"
        case .decodingError(let message):
            return "Response decoding failed: \(message)"
        case .transportError(let message):
            return "Transport error: \(message)"
        }
    }
}

public enum SymonEndpoints {
    public static let localEngineBaseURL = URL(string: "http://127.0.0.1:9100")!
    public static let publicPortalBaseURL = URL(string: "https://symoneural.com")!

    /// Normalizes a user-provided host or URL string into a clean base URL.
    /// Loopback hosts without a scheme default to `http://`; non-loopback hosts default to `https://`.
    public static func normalizedBaseURL(from raw: String) throws -> URL {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            throw SymonClientError.invalidEndpoint(raw)
        }

        let candidateString: String
        if trimmed.contains("://") {
            candidateString = trimmed
        } else {
            let lower = trimmed.lowercased()
            let isLoopback = lower == "localhost"
                || lower.hasPrefix("localhost:")
                || lower == "127.0.0.1"
                || lower.hasPrefix("127.0.0.1:")
                || lower == "[::1]"
                || lower.hasPrefix("[::1]:")
            candidateString = "\(isLoopback ? "http" : "https")://\(trimmed)"
        }

        guard var components = URLComponents(string: candidateString),
              let scheme = components.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = components.host, !host.isEmpty else {
            throw SymonClientError.invalidEndpoint(raw)
        }

        while components.path.hasSuffix("/") {
            components.path.removeLast()
        }
        guard let url = components.url else {
            throw SymonClientError.invalidEndpoint(raw)
        }
        return url
    }

    /// Appends a relative path (preserving any `?query` string) onto `baseURL` without percent-encoding `?`.
    public static func resolvePathURL(baseURL: URL, path: String) -> URL {
        let cleaned = path.hasPrefix("/") ? String(path.dropFirst()) : path
        let parts = cleaned.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)
        let pathPart = String(parts[0])
        let queryPart = parts.count > 1 ? String(parts[1]) : nil

        let withPath = pathPart.isEmpty ? baseURL : baseURL.appendingPathComponent(pathPart)
        guard let queryPart, !queryPart.isEmpty,
              var components = URLComponents(url: withPath, resolvingAgainstBaseURL: false) else {
            return withPath
        }
        components.percentEncodedQuery = queryPart
        return components.url ?? withPath
    }

    public static func normalizedPathURL(host: String, path: String) -> URL? {
        guard let base = try? normalizedBaseURL(from: host) else { return nil }
        return resolvePathURL(baseURL: base, path: path)
    }
}
