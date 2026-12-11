// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import Observation
import SwiftUI
import SymonKit
import SymonInference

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
    public var ideStatus: IdeStatusResponse?
    public var ideMessages: [IdeTranscriptMessage] = []
    public var activeIdeJob: IdeJobSummary?

    public var chatModel: ChatModel
    public var isRefreshing = false
    public var statusMessage: String?
    public var errorText: String?
    public var showSettings = false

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
            authUser = loginRes.user
            if let user = loginRes.user, user.role == "owner" || user.role == "admin" {
                if let minted = try? await client.mintAdminToken(label: "SymonControl iPhone") {
                    bearerToken = minted.token.token
                }
            }
            statusMessage = "Connected as \(loginRes.user?.email ?? "admin")"
            await refreshAll()
            return true
        } catch {
            errorText = "Sign-in failed: \(error)"
            return false
        }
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

    public func sendIdePrompt(_ prompt: String, mode: String, continueSelected: Bool) async {
        errorText = nil
        statusMessage = nil
        do {
            let client = try makeClient()
            let conv = continueSelected ? selectedConversationId : ""
            let dispatched = try await client.dispatchIdePrompt(prompt: prompt, conversationId: conv, mode: mode)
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

            DotCompanionView(store: store)
                .tabItem {
                    Label("Dot", systemImage: "circle.inset.filled")
                }

            IdeBridgeView(store: store)
                .tabItem {
                    Label("IDE", systemImage: "terminal.fill")
                }
        }
        .tint(Color(red: 0.18, green: 0.75, blue: 0.38))
        .sheet(isPresented: $store.showSettings) {
            SettingsSheetView(store: store)
        }
        .task {
            await store.refreshAll()
        }
    }
}
