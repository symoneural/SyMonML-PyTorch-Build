// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct IdeBridgeView: View {
    @Bindable var store: SymonControlStore
    @State private var promptDraft = ""
    @State private var mode = "accept-edits"
    @State private var continueThread = false
    @State private var isDispatching = false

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
                        Text("Accept Edits (Recommended)").tag("accept-edits")
                        Text("Plan / Read-Only").tag("plan")
                        Text("Auto").tag("auto")
                    }
                    Toggle("Resume selected agy thread", isOn: $continueThread)
                    TextField("Tell the IDE agent what to build, check, or adjust…", text: $promptDraft, axis: .vertical)
                        .lineLimit(2...5)
                    Button {
                        let p = promptDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !p.isEmpty, !isDispatching else { return }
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
                    .disabled(promptDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isDispatching)
                }

                if let job = store.activeIdeJob {
                    Section("Latest Mobile IDE Job · \(job.status.uppercased())") {
                        Text(job.prompt).font(.caption).foregroundStyle(.secondary)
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
        }
    }
}
