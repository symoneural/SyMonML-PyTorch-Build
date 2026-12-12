// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct AdminConsoleTabView: View {
    @Bindable var store: SymonControlStore
    @State private var selectedFeedbackFilter = ""
    @State private var grantAmountText = "1000"
    @State private var selectedUserId: Int?
    @State private var feedbackNoteEdit: [Int: String] = [:]

    var body: some View {
        NavigationStack {
            List {
                if let err = store.errorText, !err.isEmpty {
                    Section {
                        Text(err).font(.caption).foregroundStyle(.red)
                    }
                }

                Section {
                    Picker("Filter", selection: $selectedFeedbackFilter) {
                        Text("All").tag("")
                        Text("New").tag("new")
                        Text("Reviewing").tag("reviewing")
                        Text("Planned").tag("planned")
                        Text("Resolved").tag("resolved")
                    }
                    .pickerStyle(.segmented)

                    let visibleFeedback = store.adminFeedback.filter { item in
                        selectedFeedbackFilter.isEmpty || item.status == selectedFeedbackFilter
                    }

                    if visibleFeedback.isEmpty {
                        Text("No feedback tickets in this view.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(visibleFeedback) { item in
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(item.ticketRef)
                                        .font(.caption.monospaced().bold())
                                        .foregroundStyle(.green)
                                    Text(item.categoryLabel ?? item.category)
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                    Spacer()
                                    Text(item.statusLabel ?? item.status)
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.orange)
                                }
                                Text(item.title).font(.subheadline.bold())
                                Text(item.description).font(.caption).foregroundStyle(.secondary)
                                if let sender = item.userEmail, !sender.isEmpty {
                                    Text("From: \(sender) · \(item.createdUtc)")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                HStack(spacing: 8) {
                                    Button("Review") {
                                        Task { await store.triageFeedback(id: item.id, status: "reviewing", note: feedbackNoteEdit[item.id]) }
                                    }
                                    .buttonStyle(.bordered)
                                    Button("Plan") {
                                        Task { await store.triageFeedback(id: item.id, status: "planned", note: feedbackNoteEdit[item.id]) }
                                    }
                                    .buttonStyle(.bordered)
                                    Button("Resolve") {
                                        Task { await store.triageFeedback(id: item.id, status: "resolved", note: feedbackNoteEdit[item.id]) }
                                    }
                                    .buttonStyle(.borderedProminent)
                                }
                                .font(.caption2)
                            }
                            .padding(.vertical, 4)
                        }
                    }
                } header: {
                    Text("/suggest Feedback Inbox (\(store.adminFeedback.count))")
                }

                Section("Model Activation") {
                    if store.adminModels.isEmpty {
                        Text("Refresh Ops to load registered models.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.adminModels, id: \.id) { model in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(model.name ?? model.id).font(.subheadline)
                                    Text("\(model.id) · \(model.status ?? "registered")")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Toggle(
                                    "",
                                    isOn: Binding(
                                        get: { model.enabled ?? false },
                                        set: { val in
                                            Task { await store.toggleModelEnabled(modelId: model.id, enabled: val) }
                                        }
                                    )
                                )
                                .labelsHidden()
                            }
                        }
                    }
                }

                Section("Customers & Grants (\(store.adminUsers.count))") {
                    ForEach(store.adminUsers.prefix(15)) { usr in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(usr.email).font(.subheadline)
                                Text("\(usr.role) · #\(usr.id)")
                                    .font(.caption2.monospaced())
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("+1k") {
                                Task { await store.grantTokens(userId: usr.id, tokens: 1000) }
                            }
                            .font(.caption2.monospaced())
                            .buttonStyle(.bordered)
                        }
                    }
                }
            }
            .navigationTitle("Admin")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await store.refreshAll() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                }
            }
            .refreshable {
                await store.refreshAll()
            }
        }
    }
}
