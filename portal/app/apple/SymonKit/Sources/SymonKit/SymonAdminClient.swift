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

    public func login(email: String, password: String) async throws -> LoginResponse {
        let encoded = try JSONEncoder().encode(LoginPayload(email: email, password: password))
        let req = makeURLRequest(path: "api/auth/login", method: "POST", body: encoded)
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

    public func dispatchIdePrompt(prompt: String, conversationId: String = "", mode: String = "accept-edits") async throws -> IdeDispatchResponse {
        let body = try JSONSerialization.data(withJSONObject: [
            "prompt": prompt,
            "conversation_id": conversationId,
            "mode": mode,
        ])
        let req = makeURLRequest(path: "api/admin/ide/dispatch", method: "POST", body: body)
        return try await performRaw(req, as: IdeDispatchResponse.self)
    }

    public func fetchIdeJob(jobId: String) async throws -> IdeDispatchResponse {
        let req = makeURLRequest(path: "api/admin/ide/jobs/\(jobId)")
        return try await performRaw(req, as: IdeDispatchResponse.self)
    }
}
