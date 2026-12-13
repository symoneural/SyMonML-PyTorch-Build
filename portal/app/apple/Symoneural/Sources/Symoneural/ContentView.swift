// SPDX-License-Identifier: Apache-2.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit
import SymonInference

struct ContentView: View {
    @Bindable var store: PublicSymonStore

    var body: some View {
        NavigationStack {
            ZStack {
                SymonTheme.bg.ignoresSafeArea()
                VStack(spacing: 0) {
                    transcript
                    composerArea
                }
            }
            .navigationTitle("SyMoNeuRaL")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        store.showDrawer = true
                    } label: {
                        Image(systemName: "line.3.horizontal")
                            .foregroundStyle(SymonTheme.fg)
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    HStack(spacing: 10) {
                        Button {
                            store.startNewConversation()
                        } label: {
                            Image(systemName: "square.and.pencil")
                                .foregroundStyle(SymonTheme.fg)
                        }
                        Button {
                            store.showAccountSheet = true
                        } label: {
                            balancePill
                        }
                    }
                }
            }
            .sheet(isPresented: $store.showDrawer) {
                drawerSheet
            }
            .sheet(isPresented: $store.showAccountSheet) {
                PublicAccountView(store: store)
            }
            .sheet(isPresented: $store.showToolsSheet) {
                PublicToolsView(store: store)
            }
            .sheet(isPresented: $store.showSuggestSheet) {
                PublicSuggestView(store: store)
            }
        }
        .tint(SymonTheme.green)
    }

    private var balancePill: some View {
        HStack(spacing: 5) {
            Circle()
                .fill(store.user == nil ? SymonTheme.amber : SymonTheme.green)
                .frame(width: 7, height: 7)
            if let bal = store.balance {
                Text("\(bal.balanceTokens.formatted()) tok")
                    .font(.caption.monospaced())
            } else {
                Text(store.user == nil ? "Sign in" : "Account")
                    .font(.caption.weight(.medium))
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(SymonTheme.surfaceElevated, in: Capsule())
        .foregroundStyle(SymonTheme.fg)
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 20) {
                    if store.chatModel.messages.isEmpty {
                        welcomeHero
                    }
                    ForEach(store.chatModel.messages) { msg in
                        EditorialMessageRow(message: msg).id(msg.id)
                    }
                    if let error = store.chatModel.errorText, !error.isEmpty {
                        Text(error)
                            .font(.footnote)
                            .foregroundStyle(.red)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 20)
            }
            .onChange(of: store.chatModel.messages.count) {
                if let last = store.chatModel.messages.last {
                    proxy.scrollTo(last.id, anchor: .bottom)
                }
            }
        }
    }

    private var welcomeHero: some View {
        VStack(spacing: 10) {
            Image(systemName: "diamond.fill")
                .font(.system(size: 28))
                .foregroundStyle(SymonTheme.green)
            Text("Symon 27B")
                .font(.title2.weight(.semibold))
                .foregroundStyle(SymonTheme.fg)
            Text("Chat, Code, Sigils, Image & Web Tools")
                .font(.subheadline)
                .foregroundStyle(SymonTheme.fgSecondary)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 56)
    }

    private var composerArea: some View {
        VStack(spacing: 8) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(StudioMode.allCases) { mode in
                        Button(mode.label) {
                            store.chatModel.studioMode = mode
                        }
                        .font(.caption.weight(store.chatModel.studioMode == mode ? .semibold : .regular))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(
                            store.chatModel.studioMode == mode ? SymonTheme.surfaceElevated : SymonTheme.surface,
                            in: Capsule()
                        )
                        .foregroundStyle(store.chatModel.studioMode == mode ? SymonTheme.fg : SymonTheme.fgSecondary)
                    }

                    Divider().frame(height: 16)

                    Button {
                        store.chatModel.reasoningEnabled.toggle()
                    } label: {
                        HStack(spacing: 4) {
                            Circle()
                                .fill(store.chatModel.reasoningEnabled ? SymonTheme.green : SymonTheme.fgSecondary)
                                .frame(width: 6, height: 6)
                            Text(store.chatModel.reasoningEnabled ? "Reason On" : "Direct")
                        }
                        .font(.caption.weight(.medium))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(SymonTheme.surface, in: Capsule())
                        .foregroundStyle(SymonTheme.fg)
                    }

                    if store.chatModel.reasoningEnabled {
                        ForEach([ReasoningEffort.moderate, .high, .ultra]) { eff in
                            Button(eff.label) {
                                store.chatModel.reasoningEffort = eff
                            }
                            .font(.caption.weight(store.chatModel.reasoningEffort == eff ? .semibold : .regular))
                            .padding(.horizontal, 9)
                            .padding(.vertical, 5)
                            .background(
                                store.chatModel.reasoningEffort == eff ? SymonTheme.surfaceElevated : Color.clear,
                                in: Capsule()
                            )
                            .foregroundStyle(store.chatModel.reasoningEffort == eff ? SymonTheme.amber : SymonTheme.fgSecondary)
                        }
                    }
                }
            }

            HStack(alignment: .bottom, spacing: 8) {
                Button {
                    store.showToolsSheet = true
                } label: {
                    Image(systemName: "slider.horizontal.3")
                        .foregroundStyle(SymonTheme.fgSecondary)
                        .frame(width: 34, height: 34)
                }

                TextField("Message Symon… (or /suggest)", text: $store.chatModel.draft, axis: .vertical)
                    .lineLimit(1...5)
                    .foregroundStyle(SymonTheme.fg)
                    .padding(.vertical, 6)

                Button {
                    let trimmed = store.chatModel.draft.trimmingCharacters(in: .whitespacesAndNewlines)
                    if trimmed.lowercased().hasPrefix("/suggest") {
                        store.showSuggestSheet = true
                    } else {
                        Task { await store.sendMessage() }
                    }
                } label: {
                    Image(systemName: store.chatModel.isWorking ? "stop.circle.fill" : "arrow.up.circle.fill")
                        .font(.title2)
                        .foregroundStyle(
                            store.chatModel.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !store.chatModel.isWorking
                                ? SymonTheme.fgSecondary
                                : SymonTheme.fg
                        )
                }
                .disabled(store.chatModel.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !store.chatModel.isWorking)
            }
            .padding(10)
            .background(SymonTheme.surface, in: RoundedRectangle(cornerRadius: 16))
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(SymonTheme.bg)
    }

    private var drawerSheet: some View {
        NavigationStack {
            List {
                Section("Quick Actions") {
                    Button {
                        store.startNewConversation()
                    } label: {
                        Label("New Chat", systemImage: "plus.bubble")
                    }
                    Button {
                        store.showDrawer = false
                        store.showToolsSheet = true
                    } label: {
                        Label("Tools & Privacy", systemImage: "wrench.and.screwdriver")
                    }
                    Button {
                        store.showDrawer = false
                        if store.user == nil {
                            store.showAccountSheet = true
                        } else {
                            store.showSuggestSheet = true
                        }
                    } label: {
                        HStack {
                            Label("/suggest Feedback", systemImage: "bubble.left.and.exclamationmark.bubble.right")
                            Spacer()
                            Text("0t")
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                    }
                    Button {
                        store.showDrawer = false
                        store.showAccountSheet = true
                    } label: {
                        Label(store.user == nil ? "Sign In / Create Account" : "Account & Tokens", systemImage: "person.crop.circle")
                    }
                }

                Section("Conversations") {
                    if store.conversations.isEmpty {
                        Text("No conversations saved on this device yet.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.conversations) { conv in
                            Button {
                                store.selectConversation(conv)
                            } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(conv.title)
                                        .font(.subheadline)
                                        .lineLimit(1)
                                    Text("\(conv.messages.count) messages")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("SyMoNeuRaL")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { store.showDrawer = false }
                }
            }
        }
    }
}

private struct EditorialMessageRow: View {
    let message: Message
    @State private var showThought = false

    var body: some View {
        if message.role == .user {
            HStack {
                Spacer(minLength: 44)
                Text(message.text)
                    .font(.body)
                    .foregroundStyle(SymonTheme.fg)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(SymonTheme.surfaceElevated, in: RoundedRectangle(cornerRadius: 16))
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    Circle()
                        .fill(SymonTheme.green)
                        .frame(width: 18, height: 18)
                        .overlay(Text("S").font(.caption2.bold()).foregroundStyle(.black))
                    Text("Symon 27B")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(SymonTheme.fgSecondary)
                    if let eff = message.reasoningEffort, eff != .off {
                        Text("Reasoning · \(eff.label)")
                            .font(.caption2.monospaced())
                            .foregroundStyle(SymonTheme.fgSecondary)
                    }
                }

                if !message.reasoningText.isEmpty {
                    DisclosureGroup("Thought process", isExpanded: $showThought) {
                        Text(message.reasoningText)
                            .font(.caption)
                            .foregroundStyle(SymonTheme.fgSecondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.top, 4)
                    }
                    .font(.caption.monospaced())
                    .foregroundStyle(SymonTheme.fgSecondary)
                    .padding(10)
                    .background(SymonTheme.surface, in: RoundedRectangle(cornerRadius: 10))
                }

                if message.text.isEmpty && message.streaming {
                    Text("Thinking…")
                        .font(.subheadline)
                        .foregroundStyle(SymonTheme.fgSecondary)
                } else {
                    Text(message.text)
                        .font(.body)
                        .foregroundStyle(SymonTheme.fg)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }

                if let urlStr = message.artifactURL, let url = URL(string: urlStr) {
                    AsyncImage(url: url) { phase in
                        switch phase {
                        case .success(let img):
                            img.resizable()
                                .scaledToFit()
                                .frame(maxHeight: 280)
                                .clipShape(RoundedRectangle(cornerRadius: 12))
                        default:
                            ProgressView()
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
