// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI

struct SettingsSheetView: View {
    @Bindable var store: SymonControlStore
    @Environment(\.dismiss) private var dismiss
    @State private var email = "gmcdonald@symoneural.com"
    @State private var password = ""
    @State private var busy = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Server Endpoint") {
                    TextField("https://symoneural.com", text: $store.host)
                        #if os(iOS)
                        .autocapitalization(.none)
                        .keyboardType(.URL)
                        #endif
                }

                Section("Option 1 · Owner Sign In (Mints 7-Day + Mobile Key)") {
                    TextField("Owner Email", text: $email)
                        #if os(iOS)
                        .autocapitalization(.none)
                        .keyboardType(.emailAddress)
                        #endif
                    SecureField("Password", text: $password)
                    Button {
                        guard !busy else { return }
                        busy = true
                        Task {
                            let ok = await store.signIn(email: email, password: password)
                            busy = false
                            if ok {
                                password = ""
                                dismiss()
                            }
                        }
                    } label: {
                        Text(busy ? "Signing In…" : "Sign In & Connect")
                    }
                    .disabled(email.isEmpty || password.isEmpty || busy)
                }

                Section("Option 2 · Paste Bearer Admin Token (Optional)") {
                    SecureField("Admin Token / API Key", text: $store.bearerToken)
                        #if os(iOS)
                        .autocapitalization(.none)
                        #endif
                    if !store.bearerToken.isEmpty {
                        Button("Clear Saved Token", role: .destructive) {
                            store.bearerToken = ""
                        }
                    }
                }

                if let u = store.authUser {
                    Section("Connected Account") {
                        Text("\(u.email) · \(u.role)")
                            .font(.footnote.monospaced())
                            .foregroundStyle(.green)
                    }
                }

                if let err = store.errorText {
                    Section("Connection Status") {
                        Text(err).font(.footnote).foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle("Connection")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        Task { await store.refreshAll() }
                        dismiss()
                    }
                }
            }
        }
    }
}
