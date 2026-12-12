// SPDX-License-Identifier: Apache-2.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import Observation
import SwiftUI
import SymonKit
import SymonInference

enum SymonTheme {
    static let bg = Color(red: 0x17 / 255.0, green: 0x17 / 255.0, blue: 0x15 / 255.0)
    static let surface = Color(red: 0x1E / 255.0, green: 0x1E / 255.0, blue: 0x1C / 255.0)
    static let surfaceElevated = Color(red: 0x26 / 255.0, green: 0x26 / 255.0, blue: 0x23 / 255.0)
    static let fg = Color(red: 0xEC / 255.0, green: 0xEA / 255.0, blue: 0xE4 / 255.0)
    static let fgSecondary = Color(red: 0xA8 / 255.0, green: 0xA4 / 255.0, blue: 0x9B / 255.0)
    static let green = Color(red: 0x2D / 255.0, green: 0xBE / 255.0, blue: 0x60 / 255.0)
    static let amber = Color(red: 0xE5 / 255.0, green: 0xA0 / 255.0, blue: 0x3C / 255.0)
}

@MainActor
@Observable
public final class PublicSymonStore {
    public var host: String {
        didSet { UserDefaults.standard.set(host, forKey: "symoneural_pub_host") }
    }
    public var customerToken: String {
        didSet {
            UserDefaults.standard.set(customerToken, forKey: "symoneural_pub_token")
            chatModel.bearerToken = customerToken.isEmpty ? nil : customerToken
        }
    }

    public var user: AuthUserSummary?
    public var balance: BillingBalanceResponse?
    public var packs: [TokenPackSummary] = []
    public var openMcpServers: [OpenMcpServerSummary] = []
    public var myFeedback: [FeedbackItemSummary] = []
    public var conversations: [SymonConversation] = []
    public var activeConversationId: String?

    public var chatModel: ChatModel
    public var showDrawer = false
    public var showAccountSheet = false
    public var showToolsSheet = false
    public var showSuggestSheet = false
    public var authBusy = false
    public var authMessage: String?
    public var lastCutoutResult: SigilCutoutResponse?

    public init() {
        let savedHost = UserDefaults.standard.string(forKey: "symoneural_pub_host") ?? "https://symoneural.com"
        let savedToken = UserDefaults.standard.string(forKey: "symoneural_pub_token") ?? ""
        self.host = savedHost
        self.customerToken = savedToken
        self.chatModel = ChatModel(
            host: savedHost,
            modelID: "symon",
            bearerToken: savedToken.isEmpty ? nil : savedToken
        )
        loadLocalConversations()
    }

    public func makeClient() throws -> SymonAPIClient {
        let tok = customerToken.trimmingCharacters(in: .whitespacesAndNewlines)
        return try SymonAPIClient(host: host, bearerToken: tok.isEmpty ? nil : tok)
    }

    public func bootstrap() async {
        do {
            let client = try makeClient()
            if let packResp = try? await client.fetchBillingPacks() {
                packs = packResp.packs
            }
            let me = try await client.fetchMe()
            user = me.user
            if user != nil {
                await refreshCustomerState()
            }
        } catch {
            // Keep guest state gracefully offline/unauthenticated
        }
    }

    public func refreshCustomerState() async {
        guard let client = try? makeClient() else { return }
        async let balTask = client.fetchBillingBalance()
        async let mcpTask = client.fetchOpenMcpCatalog()
        async let fbTask = client.fetchMyFeedback()
        balance = try? await balTask
        if let mcp = try? await mcpTask {
            openMcpServers = mcp.resolvedServers
        }
        if let fb = try? await fbTask {
            myFeedback = fb.items
        }
    }

    public func signIn(email: String, password: String) async -> Bool {
        authBusy = true
        authMessage = nil
        defer { authBusy = false }
        do {
            let client = try makeClient()
            let res = try await client.login(email: email.trimmingCharacters(in: .whitespacesAndNewlines), password: password)
            user = res.user
            if let created = try? await client.createCustomerApiToken(label: "SyMoNeuRaL iOS") {
                customerToken = created.token.token
            }
            await refreshCustomerState()
            return true
        } catch {
            authMessage = String(describing: error)
            return false
        }
    }

    public func register(email: String, password: String) async -> Bool {
        authBusy = true
        authMessage = nil
        defer { authBusy = false }
        do {
            let client = try makeClient()
            let res = try await client.registerCustomer(email: email.trimmingCharacters(in: .whitespacesAndNewlines), password: password)
            user = res.user
            if let created = try? await client.createCustomerApiToken(label: "SyMoNeuRaL iOS") {
                customerToken = created.token.token
            }
            await refreshCustomerState()
            return true
        } catch {
            authMessage = String(describing: error)
            return false
        }
    }

    public func signOut() async {
        if let client = try? makeClient() {
            _ = try? await client.logout()
        }
        user = nil
        balance = nil
        myFeedback = []
        customerToken = ""
        chatModel.reset()
    }

    public func sendMessage() async {
        if user == nil {
            showAccountSheet = true
            return
        }
        chatModel.host = host
        await chatModel.send()
        persistActiveConversation()
        await refreshCustomerState()
    }

    public func cutStickerFromImageData(_ data: Data) async {
        guard user != nil else {
            showAccountSheet = true
            return
        }
        do {
            let client = try makeClient()
            let res = try await client.cutoutSigil(imageBase64: data.base64EncodedString(), key: "green", size: 512)
            lastCutoutResult = res
            let urlStr = SymonEndpoints.normalizedPathURL(host: host, path: res.url)?.absoluteString
            chatModel.messages.append(
                Message(
                    role: .assistant,
                    text: "Sticker cutout ready (`\(res.width ?? 512)×\(res.height ?? 512)` · \(res.matte ?? "cutout")).",
                    artifactURL: urlStr,
                    mode: .sigil
                )
            )
            persistActiveConversation()
            await refreshCustomerState()
        } catch {
            chatModel.errorText = String(describing: error)
        }
    }

    public func startNewConversation() {
        persistActiveConversation()
        activeConversationId = nil
        chatModel.reset()
        showDrawer = false
    }

    public func selectConversation(_ conv: SymonConversation) {
        persistActiveConversation()
        activeConversationId = conv.id
        chatModel.messages = conv.messages
        chatModel.errorText = nil
        showDrawer = false
    }

    public func persistActiveConversation() {
        guard !chatModel.messages.isEmpty else { return }
        let titleCandidate = chatModel.messages.first(where: { $0.role == .user })?.text.prefix(48) ?? "Conversation"
        let id = activeConversationId ?? UUID().uuidString
        activeConversationId = id
        let conv = SymonConversation(id: id, title: String(titleCandidate), messages: chatModel.messages, updatedAt: Date())
        conversations.removeAll(where: { $0.id == id })
        conversations.insert(conv, at: 0)
        if conversations.count > 40 {
            conversations = Array(conversations.prefix(40))
        }
        saveLocalConversations()
    }

    private func historyFileURL() -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        let dir = base.appendingPathComponent("SyMoNeuRaL", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("conversations_v1.json")
    }

    private func loadLocalConversations() {
        let url = historyFileURL()
        guard let data = try? Data(contentsOf: url),
              let decoded = try? JSONDecoder().decode([SymonConversation].self, from: data) else {
            return
        }
        conversations = decoded
    }

    private func saveLocalConversations() {
        guard let data = try? JSONEncoder().encode(conversations) else { return }
        try? data.write(to: historyFileURL(), options: .atomic)
    }
}

@main
struct SyMoNeuRaLApp: App {
    @State private var store = PublicSymonStore()

    var body: some Scene {
        WindowGroup {
            ContentView(store: store)
                .preferredColorScheme(.dark)
                .task {
                    await store.bootstrap()
                }
        }
    }
}
