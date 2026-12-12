// SPDX-License-Identifier: Apache-2.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit
import SymonInference
#if canImport(PhotosUI) && canImport(UIKit)
import PhotosUI
import UIKit
import UniformTypeIdentifiers

private struct SigilPhotoPicker: UIViewControllerRepresentable {
    let onPicked: @MainActor @Sendable (Data) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onPicked: onPicked)
    }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration(photoLibrary: .shared())
        config.selectionLimit = 1
        config.filter = .images
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate, @unchecked Sendable {
        private let onPicked: @MainActor @Sendable (Data) -> Void

        init(onPicked: @escaping @MainActor @Sendable (Data) -> Void) {
            self.onPicked = onPicked
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            DispatchQueue.main.async {
                picker.dismiss(animated: true)
            }
            guard let provider = results.first?.itemProvider else { return }
            let typeId = provider.registeredContentTypes.first?.identifier ?? UTType.image.identifier
            let callback = self.onPicked
            provider.loadDataRepresentation(forTypeIdentifier: typeId) { data, _ in
                guard let data, !data.isEmpty else { return }
                Task { @MainActor in
                    callback(data)
                }
            }
        }
    }
}
#endif

struct PublicToolsView: View {
    @Bindable var store: PublicSymonStore
    @Environment(\.dismiss) private var dismiss
    @State private var showPhotoPicker = false

    var body: some View {
        NavigationStack {
            List {
                Section("External Tool Privacy Mode") {
                    Picker("Privacy Mode", selection: $store.chatModel.privacyMode) {
                        ForEach(McpPrivacyMode.allCases) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                    Toggle("Enable Web & Public MCP Tools", isOn: $store.chatModel.openMcpEnabled)
                }

                #if canImport(PhotosUI) && canImport(UIKit)
                Section("Sigils / Symoji Cutout") {
                    Button {
                        showPhotoPicker = true
                    } label: {
                        Label("Pick Photo for Transparent Sticker (25t)", systemImage: "photo.on.rectangle.angled")
                    }
                }
                #endif

                Section("Available First-Party & Open MCP Tools") {
                    if store.openMcpServers.isEmpty {
                        Text("Sign in to inspect live tool availability.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.openMcpServers) { srv in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(srv.displayName).font(.subheadline)
                                    Text("\(srv.transport ?? "stdio") · \((srv.authRequired ?? false) ? "Auth" : "Keyless")")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Image(systemName: (srv.enabled ?? true) ? "checkmark.circle.fill" : "pause.circle")
                                    .foregroundStyle((srv.enabled ?? true) ? SymonTheme.green : .secondary)
                            }
                        }
                    }
                }
            }
            .navigationTitle("Tools")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            #if canImport(PhotosUI) && canImport(UIKit)
            .sheet(isPresented: $showPhotoPicker) {
                SigilPhotoPicker { data in
                    Task {
                        await store.cutStickerFromImageData(data)
                        dismiss()
                    }
                }
            }
            #endif
        }
    }
}

struct PublicSuggestView: View {
    @Bindable var store: PublicSymonStore
    @Environment(\.dismiss) private var dismiss
    @State private var rawInput = ""
    @State private var category = "feature_request"
    @State private var title = ""
    @State private var details = ""
    @State private var shareContext = false
    @State private var step = "compose" // compose | confirm | submitted
    @State private var busy = false
    @State private var errorMsg = ""
    @State private var submittedTicket: FeedbackItemSummary?

    var body: some View {
        NavigationStack {
            Form {
                Section("/suggest · Zero Token Feedback") {
                    if step == "submitted", let t = submittedTicket {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Submitted \(t.ticketRef)")
                                .font(.headline)
                                .foregroundStyle(SymonTheme.green)
                            Text(t.title).font(.subheadline.bold())
                            Text(t.description).font(.caption).foregroundStyle(.secondary)
                        }
                        Button("Send Another Suggestion") {
                            step = "compose"
                            rawInput = ""
                            title = ""
                            details = ""
                            submittedTicket = nil
                        }
                    } else if step == "confirm" {
                        Picker("Category", selection: $category) {
                            Text("Feature Request").tag("feature_request")
                            Text("Bug Report").tag("bug_report")
                            Text("Improvement").tag("improvement")
                            Text("General Feedback").tag("general_feedback")
                        }
                        TextField("Title", text: $title)
                        TextField("Description", text: $details, axis: .vertical).lineLimit(3...6)
                        Toggle("Attach recent chat excerpt", isOn: $shareContext)
                        Button(busy ? "Sending…" : "Confirm & Submit (0 tokens)") {
                            Task { await confirmSubmit() }
                        }
                        .disabled(busy || title.count < 4 || details.count < 8)
                    } else {
                        TextField("Describe a feature request, bug, or improvement…", text: $rawInput, axis: .vertical)
                            .lineLimit(3...6)
                        Button(busy ? "Organizing…" : "Review Draft (0 tokens)") {
                            Task { await organizeDraft() }
                        }
                        .disabled(busy || rawInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }

                    if !errorMsg.isEmpty {
                        Text(errorMsg).font(.caption).foregroundStyle(.red)
                    }
                }

                if !store.myFeedback.isEmpty {
                    Section("Your Submissions") {
                        ForEach(store.myFeedback) { item in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(item.ticketRef).font(.caption.monospaced().bold())
                                    Spacer()
                                    Text(item.statusLabel ?? item.status)
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(SymonTheme.amber)
                                }
                                Text(item.title).font(.subheadline)
                            }
                        }
                    }
                }
            }
            .navigationTitle("/suggest Feedback")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .onAppear {
                let draft = store.chatModel.draft.trimmingCharacters(in: .whitespacesAndNewlines)
                if draft.lowercased().hasPrefix("/suggest") {
                    rawInput = draft.replacingOccurrences(of: "/suggest", with: "", options: .caseInsensitive).trimmingCharacters(in: .whitespaces)
                    store.chatModel.draft = ""
                }
            }
        }
    }

    private func organizeDraft() async {
        busy = true
        errorMsg = ""
        defer { busy = false }
        do {
            let client = try store.makeClient()
            let res = try await client.organizeFeedback(text: rawInput)
            category = res.draft.category
            title = res.draft.title
            details = res.draft.description
            step = "confirm"
        } catch {
            errorMsg = String(describing: error)
        }
    }

    private func confirmSubmit() async {
        busy = true
        errorMsg = ""
        defer { busy = false }
        let excerpt: String
        if shareContext {
            excerpt = store.chatModel.messages.suffix(6).map { "\($0.role.rawValue): \($0.text.prefix(240))" }.joined(separator: "\n")
        } else {
            excerpt = ""
        }
        do {
            let client = try store.makeClient()
            let res = try await client.submitFeedback(
                category: category,
                title: title,
                description: details,
                conversationConsent: shareContext,
                conversationExcerpt: excerpt
            )
            submittedTicket = res.feedback
            step = "submitted"
            await store.refreshCustomerState()
        } catch {
            errorMsg = String(describing: error)
        }
    }
}
