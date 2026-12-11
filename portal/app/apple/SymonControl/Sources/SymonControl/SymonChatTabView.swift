// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit
import SymonInference

struct SymonChatTabView: View {
    @Bindable var store: SymonControlStore

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 12) {
                            if store.chatModel.messages.isEmpty {
                                VStack(alignment: .leading, spacing: 8) {
                                    Text("Symon Commercial & Ops Chat")
                                        .font(.headline)
                                    Text("Streams directly from your workstation's CPU inference server (0 MiB VRAM stolen from training).")
                                        .font(.subheadline)
                                        .foregroundStyle(.secondary)
                                }
                                .padding()
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
                            }

                            ForEach(store.chatModel.messages) { msg in
                                HStack {
                                    if msg.role == .user { Spacer(minLength: 36) }
                                    Text(msg.text.isEmpty && msg.streaming ? "Thinking…" : msg.text)
                                        .textSelection(.enabled)
                                        .padding(12)
                                        .background(
                                            msg.role == .user
                                                ? Color(red: 0.18, green: 0.75, blue: 0.38).opacity(0.22)
                                                : Color.secondary.opacity(0.16),
                                            in: RoundedRectangle(cornerRadius: 14)
                                        )
                                    if msg.role != .user { Spacer(minLength: 36) }
                                }
                                .id(msg.id)
                            }

                            if let err = store.chatModel.errorText {
                                Text(err)
                                    .font(.footnote)
                                    .foregroundStyle(.red)
                            }
                        }
                        .padding()
                    }
                    .onChange(of: store.chatModel.messages.count) {
                        if let last = store.chatModel.messages.last {
                            proxy.scrollTo(last.id, anchor: .bottom)
                        }
                    }
                }

                Divider()
                HStack(spacing: 8) {
                    TextField("Ask Symon…", text: $store.chatModel.draft, axis: .vertical)
                        .textFieldStyle(.roundedBorder)
                        .lineLimit(1...4)
                    Button {
                        store.syncChatConfig()
                        Task { await store.chatModel.send() }
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.title2)
                    }
                    .disabled(store.chatModel.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || store.chatModel.isWorking)
                }
                .padding(12)
            }
            .navigationTitle("Symon Chat")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Clear") { store.chatModel.reset() }
                        .disabled(store.chatModel.messages.isEmpty)
                }
            }
        }
    }
}
