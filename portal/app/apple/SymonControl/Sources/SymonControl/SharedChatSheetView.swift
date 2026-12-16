// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import SwiftUI
import SymonKit

struct SharedChatSheetView: View {
    @Bindable var store: SymonControlStore
    let shareId: String

    @Environment(\.dismiss) private var dismiss
    @State private var document: SharedChatDocument?
    @State private var isLoading = true
    @State private var isMissing = false
    @State private var errorMessage: String?

    var body: some View {
        NavigationStack {
            Group {
                if isLoading {
                    VStack(spacing: 12) {
                        ProgressView()
                        Text("Opening shared chat…")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if isMissing {
                    VStack(spacing: 12) {
                        Image(systemName: "link.badge.plus")
                            .font(.largeTitle)
                            .foregroundStyle(.secondary)
                        Text("This chat isn't shared")
                            .font(.headline)
                        Text("The link may be mistyped, or its owner stopped sharing it.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    .padding(24)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let errorMessage {
                    VStack(spacing: 12) {
                        Image(systemName: "exclamationmark.triangle")
                            .font(.largeTitle)
                            .foregroundStyle(.orange)
                        Text("Couldn't load shared chat")
                            .font(.headline)
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                        Button("Retry") {
                            Task { await loadSharedChat() }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    .padding(24)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let doc = document {
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 14) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Shared \(formattedDate(doc.updatedAt)) · read-only")
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.secondary)
                                Text("A read-only snapshot. It doesn't change when the owner keeps chatting.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))

                            ForEach(Array(doc.messages.enumerated()), id: \.offset) { _, msg in
                                SharedChatMessageRow(message: msg)
                            }
                        }
                        .padding()
                    }
                }
            }
            .navigationTitle(document?.title.isEmpty == false ? (document?.title ?? "Shared Chat") : "Shared Chat")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
            .task(id: shareId) {
                await loadSharedChat()
            }
        }
    }

    private func loadSharedChat() async {
        isLoading = true
        isMissing = false
        errorMessage = nil
        do {
            let client = try store.makeClient()
            document = try await client.fetchPublicSharedChat(id: shareId)
        } catch SymonClientError.httpError(let code, _) where code == 404 {
            document = nil
            isMissing = true
        } catch {
            document = nil
            errorMessage = String(describing: error)
        }
        isLoading = false
    }

    private func formattedDate(_ epochSeconds: Double) -> String {
        let date = Date(timeIntervalSince1970: epochSeconds)
        return date.formatted(date: .abbreviated, time: .omitted)
    }
}

private struct SharedChatMessageRow: View {
    let message: SharedChatMessage

    private var isUser: Bool {
        message.role.lowercased() == "user"
    }

    var body: some View {
        HStack {
            if isUser { Spacer(minLength: 28) }
            VStack(alignment: .leading, spacing: 8) {
                if !isUser {
                    Text("Symon 27B")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                }

                if let note = message.attachmentNote, !note.isEmpty {
                    Label(note, systemImage: "paperclip")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                if let tools = message.toolExecutions, !tools.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(tools.enumerated()), id: \.offset) { _, tool in
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(tool.status == "ok" ? Color.green : Color.orange)
                                    .frame(width: 7, height: 7)
                                Text(tool.connectorLabel)
                                    .font(.caption.weight(.semibold))
                                Text(tool.toolName)
                                    .font(.caption.monospaced())
                                    .foregroundStyle(.secondary)
                                if let ms = tool.latencyMs {
                                    Text("\(Int(ms.rounded()))ms")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .padding(8)
                    .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                }

                if let cards = message.appCards, !cards.isEmpty {
                    ForEach(Array(cards.enumerated()), id: \.offset) { _, card in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(card.title ?? card.appId)
                                .font(.caption.weight(.semibold))
                            if let resultText = card.result?.text, !resultText.isEmpty {
                                Text(resultText)
                                    .font(.footnote.monospaced())
                                    .textSelection(.enabled)
                            }
                        }
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
                    }
                }

                Text(message.content)
                    .textSelection(.enabled)

                if let meta = message.meta, !meta.isEmpty {
                    Text(meta)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(12)
            .background(
                isUser
                    ? Color(red: 0.18, green: 0.75, blue: 0.38).opacity(0.22)
                    : Color.secondary.opacity(0.16),
                in: RoundedRectangle(cornerRadius: 14)
            )
            if !isUser { Spacer(minLength: 28) }
        }
    }
}
