// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct DotCompanionView: View {
    @Bindable var store: SymonControlStore
    @State private var quickPrompt = ""
    @State private var showNewTask = false
    @State private var newTitle = ""
    @State private var newInstructions = ""
    @State private var newTargetUrl = ""
    @State private var isBusy = false

    var body: some View {
        NavigationStack {
            List {
                if let dotResp = store.dot {
                    Section("Meet Your Dot · \(dotResp.dot.name)") {
                        HStack {
                            Circle()
                                .fill(.green)
                                .frame(width: 14, height: 14)
                            Text(dotResp.dot.persona)
                                .font(.subheadline)
                            Spacer()
                        }
                        HStack {
                            Text("Token Balance")
                            Spacer()
                            Text("\(dotResp.balanceTokens) tok").font(.subheadline.monospaced())
                        }
                        HStack(spacing: 8) {
                            TextField("Quick check or note prompt…", text: $quickPrompt)
                                .textFieldStyle(.roundedBorder)
                            Button("Run") {
                                let p = quickPrompt.trimmingCharacters(in: .whitespacesAndNewlines)
                                guard !isBusy else { return }
                                isBusy = true
                                quickPrompt = ""
                                Task {
                                    await store.runDotTick(prompt: p)
                                    isBusy = false
                                }
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(isBusy)
                        }
                    }

                    let pendingApprovals = dotResp.approvals.filter { $0.status == "pending" }
                    if !pendingApprovals.isEmpty {
                        Section("Approvals Needed (\(pendingApprovals.count))") {
                            ForEach(pendingApprovals) { appr in
                                VStack(alignment: .leading, spacing: 8) {
                                    Text(appr.actionSummary).font(.headline)
                                    if let payload = appr.actionPayload, !payload.isEmpty {
                                        Text(payload).font(.caption).foregroundStyle(.secondary)
                                    }
                                    HStack {
                                        Button("Approve") {
                                            Task { await store.decideApproval(id: appr.id, approve: true) }
                                        }
                                        .buttonStyle(.borderedProminent)
                                        Button("Deny", role: .destructive) {
                                            Task { await store.decideApproval(id: appr.id, approve: false) }
                                        }
                                        .buttonStyle(.bordered)
                                    }
                                }
                                .padding(.vertical, 4)
                            }
                        }
                    }

                    Section("Scheduled Read-Only Tasks (\(dotResp.tasks.count))") {
                        Button {
                            showNewTask = true
                        } label: {
                            Label("Add Background Dot Task", systemImage: "plus.circle")
                        }
                        ForEach(dotResp.tasks) { t in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(t.title).font(.subheadline.bold())
                                    Spacer()
                                    Text("every \(t.cadenceMinutes)m · \(t.status)")
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Text(t.instructions).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }

                    Section("Recent Working Notes (\(dotResp.notes.count))") {
                        ForEach(dotResp.notes) { note in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(note.title).font(.subheadline.bold())
                                Text(note.content).font(.caption)
                                Text(note.createdUtc).font(.caption2.monospaced()).foregroundStyle(.secondary)
                            }
                            .padding(.vertical, 2)
                        }
                    }
                } else {
                    Section {
                        Text("Connect as owner or customer to inspect and direct your Symon Dot.")
                            .foregroundStyle(.secondary)
                        Button("Sign In") { store.showSettings = true }
                    }
                }
            }
            .navigationTitle("Symon Dot")
            .refreshable {
                await store.refreshAll()
            }
            .sheet(isPresented: $showNewTask) {
                NavigationStack {
                    Form {
                        Section("Background Task") {
                            TextField("Title (e.g. Check symoneural.com)", text: $newTitle)
                            TextField("Instructions", text: $newInstructions, axis: .vertical)
                                .lineLimit(2...5)
                            TextField("Optional public HTTPS URL", text: $newTargetUrl)
                                #if os(iOS)
                                .autocapitalization(.none)
                                #endif
                        }
                    }
                    .navigationTitle("New Dot Task")
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Cancel") { showNewTask = false }
                        }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Save") {
                                Task {
                                    if let client = try? store.makeClient() {
                                        _ = try? await client.createDotTask(
                                            title: newTitle,
                                            instructions: newInstructions,
                                            targetUrl: newTargetUrl
                                        )
                                        await store.refreshAll()
                                    }
                                    newTitle = ""
                                    newInstructions = ""
                                    newTargetUrl = ""
                                    showNewTask = false
                                }
                            }
                            .disabled(newTitle.isEmpty || newInstructions.isEmpty)
                        }
                    }
                }
            }
        }
    }
}
