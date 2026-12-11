// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 SymonSays LLC

import SwiftUI
import SymonInference

struct ContentView: View {
    @State private var model = ChatModel()
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                transcript
                composer
            }
            .navigationTitle("symoneural")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }
                }
                ToolbarItem(placement: .cancellationAction) {
                    Button("Clear") { model.reset() }.disabled(model.messages.isEmpty)
                }
            }
            .sheet(isPresented: $showSettings) { settings }
        }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    ForEach(model.messages) { message in
                        MessageBubble(message: message).id(message.id)
                    }
                    if let error = model.errorText {
                        Text(error)
                            .font(.footnote).foregroundStyle(.red)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding()
            }
            .onChange(of: model.messages.count) {
                if let last = model.messages.last { proxy.scrollTo(last.id, anchor: .bottom) }
            }
        }
    }

    private var composer: some View {
        HStack(spacing: 8) {
            TextField("Message symon…", text: $model.draft, axis: .vertical)
                .textFieldStyle(.roundedBorder)
                .lineLimit(1...5)
                .onSubmit { Task { await model.send() } }
            Button {
                Task { await model.send() }
            } label: {
                Image(systemName: "arrow.up.circle.fill").font(.title2)
            }
            .disabled(model.draft.isEmpty || model.isWorking)
        }
        .padding()
    }

    private var settings: some View {
        NavigationStack {
            Form {
                Section("Where inference runs") {
                    Picker("Backend", selection: $model.choice) {
                        ForEach(BackendChoice.allCases) { Text($0.label).tag($0) }
                    }
                    Text("Active: \(model.activeBackendLabel)")
                        .font(.footnote).foregroundStyle(.secondary)
                    Text("On-device is private and offline. Your server runs the bigger model on your own GPU.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section("Server") {
                    TextField("Host", text: $model.host)
                        #if os(iOS)
                        .autocapitalization(.none)
                        #endif
                }
                Section("System prompt") {
                    TextField("Instructions", text: $model.instructions, axis: .vertical)
                        .lineLimit(2...6)
                }
            }
            .navigationTitle("Settings")
        }
    }
}

private struct MessageBubble: View {
    let message: Message

    var body: some View {
        HStack {
            if message.role == .user { Spacer(minLength: 40) }
            Text(message.text.isEmpty && message.streaming ? "…" : message.text)
                .padding(10)
                .background(background)
                .foregroundStyle(message.role == .user ? Color.white : Color.primary)
                .clipShape(RoundedRectangle(cornerRadius: 14))
                .textSelection(.enabled)
            if message.role == .assistant { Spacer(minLength: 40) }
        }
    }

    private var background: Color {
        message.role == .user ? .accentColor : .gray.opacity(0.2)
    }
}
