// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

extension SymonAPIClient {
    private func performRaw<T: Decodable>(_ request: URLRequest, as type: T.Type) async throws -> T {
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

    public func login(email: String, password: String) async throws -> LoginResponse {
        let encoded = try JSONEncoder().encode(LoginPayload(email: email, password: password))
        let req = makeURLRequest(path: "api/auth/login", method: "POST", body: encoded)
        return try await performRaw(req, as: LoginResponse.self)
    }

    public func githubOAuthStartURL(mobileRedirect: String = "symoncontrol://oauth/callback") -> URL? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/auth/github/start"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [
            URLQueryItem(name: "next", value: "/administration/"),
            URLQueryItem(name: "mobile_redirect", value: mobileRedirect),
        ]
        return comps?.url
    }

    public func googleOAuthStartURL(mobileRedirect: String = "symoncontrol://oauth/callback") -> URL? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/auth/google/start"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [
            URLQueryItem(name: "next", value: "/administration/"),
            URLQueryItem(name: "mobile_redirect", value: mobileRedirect),
        ]
        return comps?.url
    }

    public func exchangeOAuthCode(_ code: String) async throws -> LoginResponse {
        let encoded = try JSONEncoder().encode(OAuthExchangePayload(code: code))
        let req = makeURLRequest(path: "api/auth/oauth/exchange", method: "POST", body: encoded)
        return try await performRaw(req, as: LoginResponse.self)
    }

    public func fetchAuthStatus() async throws -> AuthStatusResponse {
        let req = makeURLRequest(path: "api/auth/status")
        return try await performRaw(req, as: AuthStatusResponse.self)
    }

    public func mintAdminToken(label: String = "SymonControl iPhone") async throws -> AdminTokenMintResponse {
        let body = try JSONSerialization.data(withJSONObject: ["label": label, "scope": "symontraining"])
        let req = makeURLRequest(path: "api/admin/tokens", method: "POST", body: body)
        return try await performRaw(req, as: AdminTokenMintResponse.self)
    }

    public func fetchAdminOpsOverview() async throws -> AdminOpsOverviewResponse {
        let req = makeURLRequest(path: "api/admin/ops/overview")
        return try await performRaw(req, as: AdminOpsOverviewResponse.self)
    }

    public func setCustomerChatEnabled(_ enabled: Bool, note: String = "Toggled from SymonControl iOS") async throws -> SimpleOkResponse {
        let body = try JSONSerialization.data(withJSONObject: ["enabled": enabled, "note": note])
        let req = makeURLRequest(path: "api/admin/settings/customer_chat_enabled", method: "PUT", body: body)
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func fetchDotOverview() async throws -> DotOverviewResponse {
        let req = makeURLRequest(path: "api/dot")
        return try await performRaw(req, as: DotOverviewResponse.self)
    }

    public func updateDotProfile(name: String, persona: String, color: String, proactiveEnabled: Bool) async throws -> SimpleOkResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "name": name,
            "persona": persona,
            "color": color,
            "proactive_enabled": proactiveEnabled,
        ])
        let req = makeURLRequest(path: "api/dot", method: "PUT", body: body)
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func createDotTask(title: String, instructions: String, targetUrl: String = "", cadenceMinutes: Int = 60) async throws -> SimpleOkResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "title": title,
            "instructions": instructions,
            "target_url": targetUrl,
            "cadence_minutes": cadenceMinutes,
        ])
        let req = makeURLRequest(path: "api/dot/tasks", method: "POST", body: body)
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func runDotTick(prompt: String = "", taskId: Int? = nil) async throws -> DotTickResponse {
        var obj: [String: Any] = ["prompt": prompt]
        if let taskId { obj["task_id"] = taskId }
        let body = try JSONSerialization.data(withJSONObject: obj)
        let req = makeURLRequest(path: "api/dot/tick", method: "POST", body: body)
        return try await performRaw(req, as: DotTickResponse.self)
    }

    public func decideDotApproval(approvalId: Int, decision: String) async throws -> SimpleOkResponse {
        let body = try JSONSerialization.data(withJSONObject: ["decision": decision])
        let req = makeURLRequest(path: "api/dot/approvals/\(approvalId)/decide", method: "POST", body: body)
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func fetchIdeStatus() async throws -> IdeStatusResponse {
        let req = makeURLRequest(path: "api/admin/ide/status")
        return try await performRaw(req, as: IdeStatusResponse.self)
    }

    public func fetchIdeMessages(conversationId: String, limit: Int = 30) async throws -> IdeTranscriptResponse {
        let req = makeURLRequest(path: "api/admin/ide/conversations/\(conversationId)/messages?limit=\(limit)")
        return try await performRaw(req, as: IdeTranscriptResponse.self)
    }

    public func fetchIdeAttachments(limit: Int = 20) async throws -> IdeAttachmentsListResponse {
        let req = makeURLRequest(path: "api/admin/ide/attachments?limit=\(limit)")
        return try await performRaw(req, as: IdeAttachmentsListResponse.self)
    }

    public func uploadIdeAttachment(filename: String, mimeType: String, data: Data) async throws -> IdeAttachmentUploadResponse {
        struct Payload: Encodable {
            let filename: String
            let mimeType: String
            let dataBase64: String

            enum CodingKeys: String, CodingKey {
                case filename
                case mimeType = "mime_type"
                case dataBase64 = "data_base64"
            }
        }
        let body = try JSONEncoder().encode(
            Payload(filename: filename, mimeType: mimeType, dataBase64: data.base64EncodedString())
        )
        let req = makeURLRequest(path: "api/admin/ide/attachments", method: "POST", body: body)
        return try await performRaw(req, as: IdeAttachmentUploadResponse.self)
    }

    public func deleteIdeAttachment(id: String) async throws -> SimpleOkResponse {
        let req = makeURLRequest(path: "api/admin/ide/attachments/\(id)", method: "DELETE")
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func dispatchIdePrompt(
        prompt: String,
        conversationId: String = "",
        mode: String = "accept-edits",
        attachmentIds: [String] = []
    ) async throws -> IdeDispatchResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "prompt": prompt,
            "conversation_id": conversationId,
            "mode": mode,
            "attachment_ids": attachmentIds,
        ])
        let req = makeURLRequest(path: "api/admin/ide/dispatch", method: "POST", body: body)
        return try await performRaw(req, as: IdeDispatchResponse.self)
    }

    public func fetchIdeJob(jobId: String) async throws -> IdeDispatchResponse {
        let req = makeURLRequest(path: "api/admin/ide/jobs/\(jobId)")
        return try await performRaw(req, as: IdeDispatchResponse.self)
    }

    public func fetchTrainingMonitor(modelId: String = "symon-14b-coder", tail: Int = 80) async throws -> TrainingMonitorResponse {
        let encoded = modelId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? modelId
        let req = makeURLRequest(path: "api/training/models/\(encoded)/monitor?tail=\(tail)")
        return try await performRaw(req, as: TrainingMonitorResponse.self)
    }

    public func fetchAdminFeedback(status: String = "", limit: Int = 100) async throws -> AdminFeedbackInboxResponse {
        var qs = "limit=\(limit)"
        if !status.isEmpty {
            let encodedStatus = status.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? status
            qs += "&status=\(encodedStatus)"
        }
        let req = makeURLRequest(path: "api/admin/feedback?\(qs)")
        return try await performRaw(req, as: AdminFeedbackInboxResponse.self)
    }

    public func updateAdminFeedback(feedbackId: Int, status: String? = nil, adminNote: String? = nil) async throws -> FeedbackSubmitResponse {
        var obj: [String: Any] = [:]
        if let status { obj["status"] = status }
        if let adminNote { obj["admin_note"] = adminNote }
        let body = try JSONSerialization.data(withJSONObject: obj)
        let req = makeURLRequest(path: "api/admin/feedback/\(feedbackId)", method: "PATCH", body: body)
        return try await performRaw(req, as: FeedbackSubmitResponse.self)
    }

    public func fetchAdminUsers() async throws -> AdminUserListResponse {
        let req = makeURLRequest(path: "api/admin/users")
        return try await performRaw(req, as: AdminUserListResponse.self)
    }

    public func fetchAdminModels() async throws -> AdminModelsResponse {
        let req = makeURLRequest(path: "api/admin/models")
        return try await performRaw(req, as: AdminModelsResponse.self)
    }

    public func setAdminModelActivation(modelId: String, enabled: Bool, note: String = "") async throws -> SimpleOkResponse {
        let encoded = modelId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? modelId
        let body = try JSONSerialization.data(withJSONObject: ["enabled": enabled, "note": note])
        let req = makeURLRequest(path: "api/admin/models/\(encoded)", method: "PUT", body: body)
        return try await performRaw(req, as: SimpleOkResponse.self)
    }

    public func grantCustomerTokens(userId: Int, tokens: Int, note: String = "SymonControl Admin Grant") async throws -> AdminBillingGrantResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "user_id": userId,
            "tokens": tokens,
            "note": note,
        ])
        let req = makeURLRequest(path: "api/admin/billing/grant", method: "POST", body: body)
        return try await performRaw(req, as: AdminBillingGrantResponse.self)
    }
}
