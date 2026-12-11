// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PhotosUI
import SwiftUI
import SymonKit
import UIKit
import UniformTypeIdentifiers

private struct PickedAttachmentData: Sendable {
    let filename: String
    let mimeType: String
    let data: Data
}

private final class PickedMediaBox: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [PickedAttachmentData] = []

    func append(_ item: PickedAttachmentData) {
        lock.lock()
        items.append(item)
        lock.unlock()
    }

    func snapshot() -> [PickedAttachmentData] {
        lock.lock()
        defer { lock.unlock() }
        return items
    }
}

/// Out-of-process iOS Photo/Video picker (`PHPickerViewController`) requiring zero full-library permission.
private struct NativePhotoPicker: UIViewControllerRepresentable {
    let selectionLimit: Int
    let onPicked: @MainActor @Sendable ([PickedAttachmentData]) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onPicked: onPicked)
    }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration(photoLibrary: .shared())
        config.selectionLimit = selectionLimit
        config.filter = .any(of: [.images, .videos])
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate, @unchecked Sendable {
        private let onPicked: @MainActor @Sendable ([PickedAttachmentData]) -> Void

        init(onPicked: @escaping @MainActor @Sendable ([PickedAttachmentData]) -> Void) {
            self.onPicked = onPicked
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            picker.dismiss(animated: true)
            guard !results.isEmpty else { return }

            let group = DispatchGroup()
            let box = PickedMediaBox()
            let callback = self.onPicked
            let stamp = Int(Date().timeIntervalSince1970)

            for (idx, item) in results.enumerated() {
                let provider = item.itemProvider
                let matchedType = provider.registeredContentTypes.first ?? .image
                let typeId = matchedType.identifier
                let ext = matchedType.preferredFilenameExtension ?? "jpg"
                let mime = matchedType.preferredMIMEType ?? "image/jpeg"
                let baseName = provider.suggestedName ?? "iphone_media_\(stamp)_\(idx + 1)"
                let filename = baseName.lowercased().hasSuffix(".\(ext.lowercased())") ? baseName : "\(baseName).\(ext)"

                group.enter()
                provider.loadDataRepresentation(forTypeIdentifier: typeId) { data, _ in
                    defer { group.leave() }
                    guard let data, !data.isEmpty else { return }
                    box.append(PickedAttachmentData(filename: filename, mimeType: mime, data: data))
                }
            }

            group.notify(queue: .main) {
                let items = box.snapshot()
                Task { @MainActor in
                    callback(items)
                }
            }
        }
    }
}

struct IdeBridgeView: View {
    @Bindable var store: SymonControlStore
    @State private var promptDraft = ""
    @State private var mode = "auto"
    @State private var continueThread = false
    @State private var isDispatching = false
    @State private var isUploadingAttachment = false
    @State private var showPhotoPicker = false
    @State private var showFileImporter = false

    private var workspaceBusy: Bool {
        store.ideStatus?.workspaceLock?.locked == true
    }

    private var canDispatch: Bool {
        let hasText = !promptDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        return (hasText || !store.pendingAttachments.isEmpty) && !isDispatching && !isUploadingAttachment && !workspaceBusy
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Antigravity IDE Connection") {
                    let rc = store.ideStatus?.remoteControl
                    HStack {
                        Image(systemName: (rc?.active == true) ? "checkmark.circle.fill" : "exclamationmark.triangle")
                            .foregroundStyle((rc?.active == true) ? .green : .orange)
                        VStack(alignment: .leading) {
                            Text((rc?.active == true) ? "Remote Daemon Active" : "Direct agy Bridge Ready")
                                .font(.subheadline.bold())
                            if let inst = rc?.instance, !inst.isEmpty {
                                Text("Instance: \(inst)").font(.caption.monospaced()).foregroundStyle(.secondary)
                            }
                        }
                        Spacer()
                        if let rawUrl = rc?.url, let link = URL(string: rawUrl) {
                            Link("Web IDE", destination: link)
                                .font(.caption.bold())
                        }
                    }

                    if let lock = store.ideStatus?.workspaceLock {
                        HStack(spacing: 8) {
                            Image(systemName: lock.locked ? "lock.fill" : "lock.open.fill")
                                .foregroundStyle(lock.locked ? .orange : .green)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(lock.locked ? "Workspace Mutex Active" : "Workspace Single-Agent Lock Ready")
                                    .font(.caption.bold())
                                if lock.locked, let activeId = lock.activeJobId, !activeId.isEmpty {
                                    Text("Locked by \(activeId) (\(lock.mode ?? "running")) — concurrent dispatches blocked.")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                } else {
                                    Text("Serializes mobile & CLI turns so two agents cannot collide on /home/google/SymonStack.")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }

                    if let convs = store.ideStatus?.conversations, !convs.isEmpty {
                        Picker("Conversation Transcript", selection: $store.selectedConversationId) {
                            ForEach(convs) { conv in
                                Text("\(conv.id.prefix(8))… · \(conv.preview ?? "")")
                                    .lineLimit(1)
                                    .tag(conv.id)
                            }
                        }
                        .onChange(of: store.selectedConversationId) {
                            Task { await store.refreshAll() }
                        }
                    }
                }

                Section("Send Instruction to IDE Agent (`agy`)") {
                    Picker("Agent Mode", selection: $mode) {
                        Text("Auto · Edits + Commands (Recommended)").tag("auto")
                        Text("Accept Edits · Files Only (Blocks Bash)").tag("accept-edits")
                        Text("Plan · Read-Only").tag("plan")
                    }
                    if mode == "accept-edits" {
                        Text("Note: Accept Edits auto-approves file edits in SymonStack, not shell commands. Use Auto for builds/git/checks.")
                            .font(.caption2)
                            .foregroundStyle(.orange)
                    }
                    Toggle("Resume selected agy thread", isOn: $continueThread)

                    HStack(spacing: 12) {
                        Button {
                            showPhotoPicker = true
                        } label: {
                            Label("Photo Library", systemImage: "photo.on.rectangle.angled")
                                .font(.subheadline.weight(.medium))
                        }
                        .buttonStyle(.bordered)
                        .disabled(isUploadingAttachment)

                        Button {
                            showFileImporter = true
                        } label: {
                            Label("Browse Files", systemImage: "doc.badge.plus")
                                .font(.subheadline.weight(.medium))
                        }
                        .buttonStyle(.bordered)
                        .disabled(isUploadingAttachment)
                    }

                    if isUploadingAttachment {
                        HStack(spacing: 8) {
                            ProgressView()
                            Text("Uploading attachment to /home/google/SymonStack…")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }

                    if !store.pendingAttachments.isEmpty {
                        ForEach(store.pendingAttachments) { att in
                            HStack(spacing: 8) {
                                Image(systemName: iconName(for: att.mimeType))
                                    .foregroundStyle(.green)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(att.filename)
                                        .font(.caption.bold())
                                        .lineLimit(1)
                                    Text("\(att.mimeType) · \(formattedSize(att.sizeBytes))")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button {
                                    store.removePendingAttachment(id: att.id)
                                } label: {
                                    Image(systemName: "xmark.circle.fill")
                                        .foregroundStyle(.secondary)
                                }
                                .buttonStyle(.borderless)
                            }
                        }
                    }

                    TextField("Tell the IDE agent what to build, check, or inspect…", text: $promptDraft, axis: .vertical)
                        .lineLimit(2...5)

                    Button {
                        let p = promptDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard canDispatch else { return }
                        isDispatching = true
                        promptDraft = ""
                        Task {
                            await store.sendIdePrompt(p, mode: mode, continueSelected: continueThread)
                            isDispatching = false
                        }
                    } label: {
                        HStack {
                            if isDispatching { ProgressView().padding(.trailing, 4) }
                            Text(isDispatching ? "Agent Running on Workstation…" : "Dispatch to IDE Agent")
                        }
                    }
                    .disabled(!canDispatch)
                }

                if let err = store.errorText, !err.isEmpty {
                    Section("Notice") {
                        Text(err).font(.caption).foregroundStyle(.red)
                    }
                }

                if !store.ideAttachments.isEmpty {
                    Section("Workstation Attachment Vault (\(store.ideAttachments.count))") {
                        ForEach(store.ideAttachments.prefix(8)) { att in
                            let alreadyQueued = store.pendingAttachments.contains(where: { $0.id == att.id })
                            HStack {
                                Image(systemName: iconName(for: att.mimeType))
                                    .foregroundStyle(.secondary)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(att.filename).font(.caption.bold()).lineLimit(1)
                                    Text("\(formattedSize(att.sizeBytes)) · \(att.id)")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button(alreadyQueued ? "Attached" : "Attach") {
                                    if alreadyQueued {
                                        store.removePendingAttachment(id: att.id)
                                    } else {
                                        store.attachExistingIdeFile(att)
                                    }
                                }
                                .buttonStyle(.bordered)
                                .font(.caption2.bold())
                            }
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button(role: .destructive) {
                                    Task { await store.deleteServerIdeAttachment(id: att.id) }
                                } label: {
                                    Label("Delete", systemImage: "trash")
                                }
                            }
                        }
                    }
                }

                if let job = store.activeIdeJob {
                    Section("Latest Mobile IDE Job · \(job.status.uppercased())") {
                        Text(job.prompt).font(.caption).foregroundStyle(.secondary)
                        if let atts = job.attachments, !atts.isEmpty {
                            Text("Attached: \(atts.map(\.filename).joined(separator: ", "))")
                                .font(.caption2.monospaced())
                                .foregroundStyle(.green)
                        }
                        if let resp = job.responseText, !resp.isEmpty {
                            Text(resp).font(.callout).textSelection(.enabled)
                        }
                        if let err = job.errorText, !err.isEmpty {
                            Text(err).font(.caption).foregroundStyle(.red)
                        }
                    }
                }

                Section("Live Session Transcript Tail (\(store.ideMessages.count))") {
                    if store.ideMessages.isEmpty {
                        Text("Select a conversation above or refresh to inspect latest workstation messages.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.ideMessages.suffix(15)) { msg in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(msg.role.uppercased())
                                    .font(.caption2.monospaced().bold())
                                    .foregroundStyle(msg.role == "user" ? .green : .secondary)
                                Text(msg.text)
                                    .font(.caption)
                                    .lineLimit(6)
                            }
                            .padding(.vertical, 2)
                        }
                    }
                }
            }
            .navigationTitle("Antigravity IDE")
            .refreshable {
                await store.refreshAll()
            }
            .sheet(isPresented: $showPhotoPicker) {
                NativePhotoPicker(selectionLimit: 4) { picked in
                    Task { await uploadPickedMedia(picked) }
                }
            }
            .fileImporter(
                isPresented: $showFileImporter,
                allowedContentTypes: [.item],
                allowsMultipleSelection: true
            ) { result in
                switch result {
                case .success(let urls):
                    Task { await uploadImportedFiles(urls) }
                case .failure(let error):
                    store.errorText = "File picker failed: \(error.localizedDescription)"
                }
            }
        }
    }

    private func uploadPickedMedia(_ items: [PickedAttachmentData]) async {
        guard !items.isEmpty else { return }
        isUploadingAttachment = true
        defer { isUploadingAttachment = false }
        for item in items {
            _ = await store.uploadIdeAttachment(filename: item.filename, mimeType: item.mimeType, data: item.data)
        }
    }

    private func uploadImportedFiles(_ urls: [URL]) async {
        isUploadingAttachment = true
        defer { isUploadingAttachment = false }
        for url in urls {
            let scoped = url.startAccessingSecurityScopedResource()
            defer {
                if scoped { url.stopAccessingSecurityScopedResource() }
            }
            do {
                let data = try Data(contentsOf: url)
                let ut = UTType(filenameExtension: url.pathExtension)
                let mime = ut?.preferredMIMEType ?? "application/octet-stream"
                _ = await store.uploadIdeAttachment(filename: url.lastPathComponent, mimeType: mime, data: data)
            } catch {
                store.errorText = "Failed reading \(url.lastPathComponent): \(error.localizedDescription)"
            }
        }
    }

    private func formattedSize(_ bytes: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file)
    }

    private func iconName(for mime: String) -> String {
        let lower = mime.lowercased()
        if lower.hasPrefix("image/") { return "photo.fill" }
        if lower.contains("pdf") { return "doc.richtext.fill" }
        if lower.contains("json") || lower.contains("text") { return "doc.text.fill" }
        return "paperclip"
    }
}
