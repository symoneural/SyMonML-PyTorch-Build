// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import Observation
import SwiftUI
import SymonKit
import SymonInference

public struct SharedChatPresentation: Identifiable, Equatable, Sendable {
    public let id: String

    public init(id: String) {
        self.id = id
    }
}

@MainActor
@Observable
public final class SymonControlStore {
    public var host: String {
        didSet { UserDefaults.standard.set(host, forKey: "symon_control_host") }
    }
    public var bearerToken: String {
        didSet { UserDefaults.standard.set(bearerToken, forKey: "symon_control_token") }
    }
    public var selectedConversationId: String {
        didSet { UserDefaults.standard.set(selectedConversationId, forKey: "symon_control_conv_id") }
    }

    public var authUser: AuthUserSummary?
    public var ops: AdminOpsOverviewResponse?
    public var dot: DotOverviewResponse?
    public var trainingMonitor: TrainingMonitorResponse?
    public var trainingLastUpdated: Date?
    public var ideStatus: IdeStatusResponse?
    public var ideMessages: [IdeTranscriptMessage] = []
    public var ideAttachments: [IdeAttachmentSummary] = []
    public var pendingAttachments: [IdeAttachmentSummary] = []
    public var activeIdeJob: IdeJobSummary?
    public var adminFeedback: [FeedbackItemSummary] = []
    public var adminUsers: [AdminUserListResponse.UserEntry] = []
    public var adminModels: [TrainingMonitorModelSummary] = []

    public var chatModel: ChatModel
    public var isRefreshing = false
    public var statusMessage: String?
    public var errorText: String?
    public var showSettings = false
    public var activeSharedChat: SharedChatPresentation?

    public init() {
        let savedHost = UserDefaults.standard.string(forKey: "symon_control_host") ?? "https://symoneural.com"
        let savedToken = UserDefaults.standard.string(forKey: "symon_control_token") ?? ""
        let savedConv = UserDefaults.standard.string(forKey: "symon_control_conv_id") ?? ""
        self.host = savedHost
        self.bearerToken = savedToken
        self.selectedConversationId = savedConv
        self.chatModel = ChatModel(
            host: savedHost,
            modelID: "symon",
            bearerToken: savedToken.isEmpty ? nil : savedToken
        )
    }

    public func makeClient() throws -> SymonAPIClient {
        let tok = bearerToken.trimmingCharacters(in: .whitespacesAndNewlines)
        return try SymonAPIClient(host: host, bearerToken: tok.isEmpty ? nil : tok)
    }

    public func syncChatConfig() {
        chatModel.host = host
        let tok = bearerToken.trimmingCharacters(in: .whitespacesAndNewlines)
        chatModel.bearerToken = tok.isEmpty ? nil : tok
    }

    @discardableResult
    public func handleIncomingURL(_ url: URL) -> Bool {
        guard let shareId = SharedChatURLParser.extractShareId(from: url, additionalHost: host) else {
            return false
        }
        activeSharedChat = SharedChatPresentation(id: shareId)
        return true
    }

    public func refreshAll() async {
        guard !isRefreshing else { return }
        isRefreshing = true
        errorText = nil
        syncChatConfig()
        defer { isRefreshing = false }

        do {
            let client = try makeClient()
            let auth = try await client.fetchAuthStatus()
            authUser = auth.user

            if auth.authorized == true || !bearerToken.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                async let opsReq = client.fetchAdminOpsOverview()
                async let dotReq = client.fetchDotOverview()
                async let ideReq = client.fetchIdeStatus()
                ops = try? await opsReq
                dot = try? await dotReq
                ideStatus = try? await ideReq
                let targetModel = resolvedTrainingModelId()
                if let mon = try? await client.fetchTrainingMonitor(modelId: targetModel, tail: 80) {
                    trainingMonitor = mon
                    trainingLastUpdated = Date()
                }
                if let atts = ideStatus?.attachments {
                    ideAttachments = atts
                }

                if selectedConversationId.isEmpty,
                   let first = ideStatus?.conversations.first {
                    selectedConversationId = first.id
                }
                if !selectedConversationId.isEmpty {
                    let msgResp = try? await client.fetchIdeMessages(conversationId: selectedConversationId, limit: 30)
                    if let msgs = msgResp?.messages {
                        ideMessages = msgs
                    }
                }
                if let fb = try? await client.fetchAdminFeedback(limit: 100) {
                    adminFeedback = fb.items
                }
                if let us = try? await client.fetchAdminUsers() {
                    adminUsers = us.users
                }
                if let md = try? await client.fetchAdminModels() {
                    adminModels = md.models
                }
            }
        } catch {
            errorText = String(describing: error)
        }
    }

    public func signIn(email: String, password: String) async -> Bool {
        errorText = nil
        statusMessage = nil
        do {
            let client = try makeClient()
            let loginRes = try await client.login(email: email.trimmingCharacters(in: .whitespacesAndNewlines), password: password)
            return await finishOwnerSignIn(client: client, loginRes: loginRes)
        } catch {
            errorText = "Sign-in failed: \(error)"
            return false
        }
    }

    public func githubOAuthStartURL() -> URL? {
        try? makeClient().githubOAuthStartURL(mobileRedirect: "symoncontrol://oauth/callback")
    }

    public func googleOAuthStartURL() -> URL? {
        try? makeClient().googleOAuthStartURL(mobileRedirect: "symoncontrol://oauth/callback")
    }

    public func signInWithOAuthCode(_ code: String) async -> Bool {
        errorText = nil
        statusMessage = nil
        do {
            let client = try makeClient()
            let loginRes = try await client.exchangeOAuthCode(code)
            return await finishOwnerSignIn(client: client, loginRes: loginRes)
        } catch {
            errorText = "GitHub sign-in failed: \(error)"
            return false
        }
    }

    private func finishOwnerSignIn(client: SymonAPIClient, loginRes: LoginResponse) async -> Bool {
        authUser = loginRes.user
        if let user = loginRes.user, user.role == "owner" || user.role == "admin" {
            if let minted = try? await client.mintAdminToken(label: "SymonControl iPhone") {
                bearerToken = minted.token.token
            }
        }
        statusMessage = "Connected as \(loginRes.user?.email ?? "admin")"
        await refreshAll()
        return true
    }

    public func toggleCustomerChat(_ enabled: Bool) async {
        errorText = nil
        do {
            let client = try makeClient()
            _ = try await client.setCustomerChatEnabled(enabled)
            statusMessage = enabled ? "Customer Chat turned ON" : "Customer Chat PAUSED"
            await refreshAll()
        } catch {
            errorText = String(describing: error)
        }
    }

    public func uploadIdeAttachment(filename: String, mimeType: String, data: Data) async -> Bool {
        errorText = nil
        do {
            let client = try makeClient()
            let res = try await client.uploadIdeAttachment(filename: filename, mimeType: mimeType, data: data)
            attachExistingIdeFile(res.attachment)
            ideAttachments.removeAll(where: { $0.id == res.attachment.id })
            ideAttachments.insert(res.attachment, at: 0)
            statusMessage = "Uploaded \(res.attachment.filename)"
            return true
        } catch {
            errorText = "Attachment upload failed: \(error)"
            return false
        }
    }

    public func attachExistingIdeFile(_ item: IdeAttachmentSummary) {
        guard !pendingAttachments.contains(where: { $0.id == item.id }) else { return }
        guard pendingAttachments.count < 6 else {
            errorText = "Up to 6 attachments per IDE dispatch."
            return
        }
        pendingAttachments.append(item)
    }

    public func removePendingAttachment(id: String) {
        pendingAttachments.removeAll(where: { $0.id == id })
    }

    public func deleteServerIdeAttachment(id: String) async {
        errorText = nil
        do {
            let client = try makeClient()
            _ = try await client.deleteIdeAttachment(id: id)
            pendingAttachments.removeAll(where: { $0.id == id })
            ideAttachments.removeAll(where: { $0.id == id })
        } catch {
            errorText = "Delete attachment failed: \(error)"
        }
    }

    public func sendIdePrompt(_ prompt: String, mode: String, continueSelected: Bool) async {
        errorText = nil
        statusMessage = nil
        do {
            let client = try makeClient()
            let conv = continueSelected ? selectedConversationId : ""
            let attIds = pendingAttachments.map(\.id)
            let effectivePrompt = prompt.isEmpty && !attIds.isEmpty ? "Inspect the attached file(s)." : prompt
            let dispatched = try await client.dispatchIdePrompt(
                prompt: effectivePrompt,
                conversationId: conv,
                mode: mode,
                attachmentIds: attIds
            )
            pendingAttachments.removeAll()
            activeIdeJob = dispatched.job
            statusMessage = "Dispatched IDE job \(dispatched.job.id)"

            for _ in 0..<75 {
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                if let updated = try? await client.fetchIdeJob(jobId: dispatched.job.id) {
                    activeIdeJob = updated.job
                    if updated.job.status != "running" && updated.job.status != "queued" {
                        if let newCid = updated.job.conversationId, !newCid.isEmpty {
                            selectedConversationId = newCid
                        }
                        break
                    }
                }
            }
            await refreshAll()
        } catch {
            errorText = String(describing: error)
        }
    }

    public func decideApproval(id: Int, approve: Bool) async {
        errorText = nil
        do {
            let client = try makeClient()
            _ = try await client.decideDotApproval(approvalId: id, decision: approve ? "approve" : "deny")
            dot = try await client.fetchDotOverview()
        } catch {
            errorText = String(describing: error)
        }
    }

    public func resolvedTrainingModelId() -> String {
        if let mid = ops?.activeTrainingModelId, !mid.isEmpty {
            return mid
        }
        if let mid = ops?.training?.activeTrainingModelId, !mid.isEmpty {
            return mid
        }
        if let mid = ops?.training?.job?.modelId, !mid.isEmpty {
            return mid
        }
        return "symon-14b-coder"
    }

    public func refreshTrainingMonitor() async {
        do {
            let client = try makeClient()
            let targetModel = resolvedTrainingModelId()
            let mon = try await client.fetchTrainingMonitor(modelId: targetModel, tail: 80)
            trainingMonitor = mon
            trainingLastUpdated = Date()
        } catch {
            errorText = String(describing: error)
        }
    }

    public func runDotTick(prompt: String = "", taskId: Int? = nil) async {
        errorText = nil
        do {
            let client = try makeClient()
            let res = try await client.runDotTick(prompt: prompt, taskId: taskId)
            statusMessage = res.detail ?? "Dot tick complete"
            dot = try await client.fetchDotOverview()
        } catch {
            errorText = String(describing: error)
        }
    }

    public func triageFeedback(id: Int, status: String, note: String? = nil) async {
        errorText = nil
        do {
            let client = try makeClient()
            _ = try await client.updateAdminFeedback(feedbackId: id, status: status, adminNote: note)
            if let fb = try? await client.fetchAdminFeedback(limit: 100) {
                adminFeedback = fb.items
            }
            statusMessage = "Updated feedback #\(id) -> \(status)"
        } catch {
            errorText = String(describing: error)
        }
    }

    public func toggleModelEnabled(modelId: String, enabled: Bool) async {
        errorText = nil
        do {
            let client = try makeClient()
            _ = try await client.setAdminModelActivation(modelId: modelId, enabled: enabled, note: "Toggled via SymonControl iOS")
            if let md = try? await client.fetchAdminModels() {
                adminModels = md.models
            }
            statusMessage = "\(modelId) \(enabled ? "enabled" : "disabled")"
        } catch {
            errorText = String(describing: error)
        }
    }

    public func grantTokens(userId: Int, tokens: Int) async {
        errorText = nil
        do {
            let client = try makeClient()
            let res = try await client.grantCustomerTokens(userId: userId, tokens: tokens)
            statusMessage = "Granted +\(tokens) tokens -> bal \(res.wallet.balanceTokens)"
        } catch {
            errorText = String(describing: error)
        }
    }
}

@main
struct SymonControlApp: App {
    @State private var store = SymonControlStore()

    var body: some Scene {
        WindowGroup {
            RootTabView(store: store)
                .preferredColorScheme(.dark)
        }
    }
}

struct RootTabView: View {
    @Bindable var store: SymonControlStore

    var body: some View {
        TabView {
            OpsDashboardView(store: store)
                .tabItem {
                    Label("Ops", systemImage: "gauge.with.dots.needle.bottom.50percent")
                }

            SymonChatTabView(store: store)
                .tabItem {
                    Label("Symon", systemImage: "bubble.left.and.bubble.right.fill")
                }

            TrainingMonitorView(store: store)
                .tabItem {
                    Label("Train", systemImage: "waveform.path.ecg")
                }

            IdeBridgeView(store: store)
                .tabItem {
                    Label("IDE", systemImage: "terminal.fill")
                }

            AdminConsoleTabView(store: store)
                .tabItem {
                    Label("Admin", systemImage: "person.2.badge.gearshape")
                }
        }
        .tint(Color(red: 0.18, green: 0.75, blue: 0.38))
        .sheet(isPresented: $store.showSettings) {
            SettingsSheetView(store: store)
        }
        .sheet(item: $store.activeSharedChat) { item in
            SharedChatSheetView(store: store, shareId: item.id)
        }
        .onOpenURL { url in
            _ = store.handleIncomingURL(url)
        }
        .task {
            await store.refreshAll()
        }
    }
}
