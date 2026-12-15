// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public final class SymonAPIClient: Sendable {
    public let baseURL: URL
    public let bearerToken: String?
    internal let session: URLSession

    public init(
        baseURL: URL = SymonEndpoints.publicPortalBaseURL,
        bearerToken: String? = nil,
        session: URLSession = .shared
    ) {
        self.baseURL = baseURL
        self.bearerToken = bearerToken
        self.session = session
    }

    public convenience init(
        host: String,
        bearerToken: String? = nil,
        session: URLSession = .shared
    ) throws {
        let normalized = try SymonEndpoints.normalizedBaseURL(from: host)
        self.init(baseURL: normalized, bearerToken: bearerToken, session: session)
    }

    public func makeURLRequest(
        path: String,
        method: String = "GET",
        body: Data? = nil,
        accept: String = "application/json"
    ) -> URLRequest {
        let cleaned = path.hasPrefix("/") ? String(path.dropFirst()) : path
        let targetURL = SymonEndpoints.resolvePathURL(baseURL: baseURL, path: cleaned)
        var req = URLRequest(url: targetURL)
        req.httpMethod = method
        req.setValue(accept, forHTTPHeaderField: "Accept")
        if let bearerToken, !bearerToken.isEmpty {
            req.setValue("Bearer \(bearerToken)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return req
    }

    private func perform<T: Decodable>(_ request: URLRequest, as type: T.Type) async throws -> T {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw SymonClientError.transportError(error.localizedDescription)
        }

        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            let msg = String(data: data, encoding: .utf8) ?? HTTPURLResponse.localizedString(forStatusCode: http.statusCode)
            throw SymonClientError.httpError(statusCode: http.statusCode, message: msg)
        }

        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw SymonClientError.decodingError(error.localizedDescription)
        }
    }

    public func listModels() async throws -> [SymonModelDescriptor] {
        let req = makeURLRequest(path: "v1/models")
        let decoded = try await perform(req, as: SymonModelsResponse.self)
        return decoded.data
    }

    public func chatCompletion(
        model: String = "symon",
        messages: [ChatCompletionMessage],
        temperature: Double = 0.2,
        maxTokens: Int? = 512
    ) async throws -> String {
        let payload = ChatCompletionRequest(
            model: model,
            messages: messages,
            temperature: temperature,
            maxTokens: maxTokens,
            stream: false
        )
        let encoded = try JSONEncoder().encode(payload)
        let req = makeURLRequest(path: "v1/chat/completions", method: "POST", body: encoded)
        let decoded = try await perform(req, as: ChatCompletionResponse.self)
        guard let first = decoded.choices.first else {
            throw SymonClientError.decodingError("No choices returned from /v1/chat/completions")
        }
        if let text = first.message?.content ?? first.text {
            return text
        }
        throw SymonClientError.decodingError("Choice lacked assistant content")
    }

    public func streamChatCompletion(
        model: String = "symon",
        messages: [ChatCompletionMessage],
        temperature: Double = 0.2,
        maxTokens: Int? = 512
    ) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let payload = ChatCompletionRequest(
                        model: model,
                        messages: messages,
                        temperature: temperature,
                        maxTokens: maxTokens,
                        stream: true
                    )
                    let encoded = try JSONEncoder().encode(payload)
                    let req = makeURLRequest(
                        path: "v1/chat/completions",
                        method: "POST",
                        body: encoded,
                        accept: "text/event-stream"
                    )

                    #if canImport(FoundationNetworking)
                    let (data, response) = try await session.data(for: req)
                    if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                        let msg = String(data: data, encoding: .utf8) ?? "HTTP error"
                        throw SymonClientError.httpError(statusCode: http.statusCode, message: msg)
                    }
                    let text = String(decoding: data, as: UTF8.self)
                    for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
                        switch SSEDeltaParser.parseLine(String(line)) {
                        case .delta(let token):
                            continuation.yield(token)
                        case .done:
                            continuation.finish()
                            return
                        case .ignored:
                            break
                        }
                    }
                    continuation.finish()
                    #else
                    let (bytes, response) = try await session.bytes(for: req)
                    if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                        throw SymonClientError.httpError(statusCode: http.statusCode, message: "HTTP \(http.statusCode)")
                    }
                    for try await line in bytes.lines {
                        switch SSEDeltaParser.parseLine(line) {
                        case .delta(let token):
                            continuation.yield(token)
                        case .done:
                            continuation.finish()
                            return
                        case .ignored:
                            break
                        }
                    }
                    continuation.finish()
                    #endif
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in
                task.cancel()
            }
        }
    }

    public func computeRavenCalc(_ calcRequest: RavenCalcRequest) async throws -> RavenCalcResponse {
        let encoded = try JSONEncoder().encode(calcRequest)
        let req = makeURLRequest(path: "api/ravencalc/compute", method: "POST", body: encoded)
        return try await perform(req, as: RavenCalcResponse.self)
    }

    public func plotRavenCalc(_ plotRequest: RavenCalcPlotRequest) async throws -> RavenCalcPlotResponse {
        let encoded = try JSONEncoder().encode(plotRequest)
        let req = makeURLRequest(path: "api/ravencalc/plot", method: "POST", body: encoded)
        return try await perform(req, as: RavenCalcPlotResponse.self)
    }

    public func fetchApps() async throws -> AppsCatalogResponse {
        let req = makeURLRequest(path: "api/apps")
        return try await perform(req, as: AppsCatalogResponse.self)
    }

    public func fetchSigilsState() async throws -> SigilsStateSummary {
        let req = makeURLRequest(path: "api/sigils/state")
        return try await perform(req, as: SigilsStateSummary.self)
    }
}
