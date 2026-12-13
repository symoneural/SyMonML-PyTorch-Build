// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

extension SymonAPIClient {
    private func decodeResponse<T: Decodable>(_ request: URLRequest, as type: T.Type) async throws -> T {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await URLSession.shared.data(for: request)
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

    public func registerCustomer(email: String, password: String) async throws -> LoginResponse {
        let encoded = try JSONEncoder().encode(LoginPayload(email: email, password: password))
        let req = makeURLRequest(path: "api/auth/register", method: "POST", body: encoded)
        return try await decodeResponse(req, as: LoginResponse.self)
    }

    public func fetchMe() async throws -> AuthStatusResponse {
        let req = makeURLRequest(path: "api/auth/me")
        return try await decodeResponse(req, as: AuthStatusResponse.self)
    }

    public func logout() async throws -> SimpleOkResponse {
        let req = makeURLRequest(path: "api/auth/logout", method: "POST", body: Data("{}".utf8))
        return try await decodeResponse(req, as: SimpleOkResponse.self)
    }

    public func createCustomerApiToken(label: String = "SyMoNeuRaL iOS") async throws -> CustomerKeyCreateResponse {
        let body = try JSONSerialization.data(withJSONObject: ["label": label])
        let req = makeURLRequest(path: "api/customer/tokens", method: "POST", body: body)
        return try await decodeResponse(req, as: CustomerKeyCreateResponse.self)
    }

    public func fetchBillingBalance() async throws -> BillingBalanceResponse {
        let req = makeURLRequest(path: "api/billing/balance")
        return try await decodeResponse(req, as: BillingBalanceResponse.self)
    }

    public func fetchBillingPacks() async throws -> BillingPacksResponse {
        let req = makeURLRequest(path: "api/billing/packs")
        return try await decodeResponse(req, as: BillingPacksResponse.self)
    }

    public func createCheckoutSession(packId: String) async throws -> CheckoutSessionResponse {
        let body = try JSONSerialization.data(withJSONObject: ["pack_id": packId])
        let req = makeURLRequest(path: "api/billing/checkout", method: "POST", body: body)
        return try await decodeResponse(req, as: CheckoutSessionResponse.self)
    }

    public func fetchOpenMcpCatalog() async throws -> OpenMcpCatalogResponse {
        let req = makeURLRequest(path: "api/chat/open-mcp/catalog")
        return try await decodeResponse(req, as: OpenMcpCatalogResponse.self)
    }

    public func generateImage(prompt: String, size: Int = 768, steps: Int = 8) async throws -> ImageGenerateResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "prompt": prompt,
            "size": size,
            "steps": steps,
        ])
        let req = makeURLRequest(path: "api/images/generate", method: "POST", body: body)
        return try await decodeResponse(req, as: ImageGenerateResponse.self)
    }

    public func renderSigil(prompt: String, key: String = "green", size: Int = 512, steps: Int = 4) async throws -> ImageGenerateResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "prompt": prompt,
            "key": key,
            "size": size,
            "steps": steps,
        ])
        let req = makeURLRequest(path: "api/sigils/render", method: "POST", body: body)
        return try await decodeResponse(req, as: ImageGenerateResponse.self)
    }

    public func cutoutSigil(imageBase64: String, key: String = "green", size: Int = 512) async throws -> SigilCutoutResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "image_base64": imageBase64,
            "mode": "cutout",
            "key": key,
            "size": size,
        ])
        let req = makeURLRequest(path: "api/sigils/from-image", method: "POST", body: body)
        return try await decodeResponse(req, as: SigilCutoutResponse.self)
    }

    public func organizeFeedback(text: String, source: String = "ios_suggest") async throws -> FeedbackOrganizeResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "text": text,
            "source": source,
        ])
        let req = makeURLRequest(path: "api/feedback/organize", method: "POST", body: body)
        return try await decodeResponse(req, as: FeedbackOrganizeResponse.self)
    }

    public func submitFeedback(
        category: String,
        title: String,
        description: String,
        conversationConsent: Bool = false,
        conversationExcerpt: String = "",
        idempotencyKey: String = UUID().uuidString
    ) async throws -> FeedbackSubmitResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "category": category,
            "title": title,
            "description": description,
            "source": "ios_suggest",
            "conversation_consent": conversationConsent,
            "conversation_excerpt": conversationExcerpt,
            "idempotency_key": idempotencyKey,
        ])
        let req = makeURLRequest(path: "api/feedback", method: "POST", body: body)
        return try await decodeResponse(req, as: FeedbackSubmitResponse.self)
    }

    public func fetchMyFeedback() async throws -> FeedbackMineResponse {
        let req = makeURLRequest(path: "api/feedback/mine")
        return try await decodeResponse(req, as: FeedbackMineResponse.self)
    }

    public func streamRichChatCompletion(
        model: String = "symon",
        messages: [ChatCompletionMessage],
        temperature: Double = 0.25,
        maxTokens: Int? = 1024,
        reasoning: Bool = true,
        reasoningEffort: ReasoningEffort = .moderate,
        openMcpEnabled: Bool = true,
        privacyMode: McpPrivacyMode = .anonymous,
        studioMode: String? = nil
    ) -> AsyncThrowingStream<SSEDeltaParser.RichEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let payload = ChatCompletionRequest(
                        model: model,
                        messages: messages,
                        temperature: temperature,
                        maxTokens: maxTokens,
                        stream: true,
                        reasoning: reasoning,
                        reasoningEffort: reasoning ? reasoningEffort.rawValue : "off",
                        openMcpEnabled: openMcpEnabled,
                        privacyMode: privacyMode.rawValue,
                        studioMode: studioMode
                    )
                    let encoded = try JSONEncoder().encode(payload)
                    let req = makeURLRequest(
                        path: "v1/chat/completions",
                        method: "POST",
                        body: encoded,
                        accept: "text/event-stream"
                    )
                    #if canImport(FoundationNetworking)
                    let (data, response) = try await URLSession.shared.data(for: req)
                    if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                        let msg = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
                        throw SymonClientError.httpError(statusCode: http.statusCode, message: msg)
                    }
                    let text = String(decoding: data, as: UTF8.self)
                    for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
                        let ev = SSEDeltaParser.parseRichLine(String(line))
                        if case .done = ev {
                            continuation.finish()
                            return
                        }
                        if case .ignored = ev { continue }
                        continuation.yield(ev)
                    }
                    continuation.finish()
                    #else
                    let (bytes, response) = try await URLSession.shared.bytes(for: req)
                    if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                        throw SymonClientError.httpError(statusCode: http.statusCode, message: "HTTP \(http.statusCode)")
                    }
                    for try await line in bytes.lines {
                        let ev = SSEDeltaParser.parseRichLine(line)
                        if case .done = ev {
                            continuation.finish()
                            return
                        }
                        if case .ignored = ev { continue }
                        continuation.yield(ev)
                    }
                    continuation.finish()
                    #endif
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
