// SPDX-License-Identifier: Apache-2.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

struct PublicAccountView: View {
    @Bindable var store: PublicSymonStore
    @Environment(\.dismiss) private var dismiss
    @State private var isSignUp = false
    @State private var email = ""
    @State private var password = ""
    @State private var confirmPassword = ""

    var body: some View {
        NavigationStack {
            Form {
                if let u = store.user {
                    Section("Account") {
                        Text(u.email).font(.headline)
                        Text("Role: \(u.role)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Button("Sign Out", role: .destructive) {
                            Task {
                                await store.signOut()
                                dismiss()
                            }
                        }
                    }

                    if let bal = store.balance {
                        Section("Token Wallet") {
                            HStack {
                                Text("Available Balance")
                                Spacer()
                                Text("\(bal.balanceTokens.formatted()) tok")
                                    .font(.headline.monospaced())
                                    .foregroundStyle(SymonTheme.green)
                            }
                            if let entries = bal.ledger?.prefix(8), !entries.isEmpty {
                                ForEach(Array(entries)) { item in
                                    HStack {
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text(item.note ?? item.kind)
                                                .font(.caption)
                                            Text(item.createdUtc)
                                                .font(.caption2)
                                                .foregroundStyle(.secondary)
                                        }
                                        Spacer()
                                        Text("\(item.deltaTokens >= 0 ? "+" : "")\(item.deltaTokens)")
                                            .font(.caption.monospaced())
                                            .foregroundStyle(item.deltaTokens >= 0 ? SymonTheme.green : SymonTheme.fgSecondary)
                                    }
                                }
                            }
                        }
                    }

                    Section("Token Packs") {
                        ForEach(store.packs) { pack in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(pack.name).font(.subheadline.bold())
                                    Spacer()
                                    Text(pack.priceDisplay).font(.subheadline.monospaced())
                                }
                                Text(pack.description)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        Text("On iOS App Store builds, token packs use StoreKit 2 In-App Purchase or web-purchased account credits consumed seamlessly across platforms.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                } else {
                    Section {
                        Picker("Auth Mode", selection: $isSignUp) {
                            Text("Sign In").tag(false)
                            Text("Create Account").tag(true)
                        }
                        .pickerStyle(.segmented)

                        TextField("Email", text: $email)
                            #if os(iOS)
                            .autocapitalization(.none)
                            .keyboardType(.emailAddress)
                            #endif
                        SecureField("Password", text: $password)
                        if isSignUp {
                            SecureField("Confirm Password", text: $confirmPassword)
                        }

                        if let msg = store.authMessage, !msg.isEmpty {
                            Text(msg)
                                .font(.caption)
                                .foregroundStyle(.red)
                        }

                        Button {
                            Task {
                                if isSignUp {
                                    guard password == confirmPassword else {
                                        store.authMessage = "Passwords do not match."
                                        return
                                    }
                                    if await store.register(email: email, password: password) {
                                        dismiss()
                                    }
                                } else {
                                    if await store.signIn(email: email, password: password) {
                                        dismiss()
                                    }
                                }
                            }
                        } label: {
                            Text(store.authBusy ? "Connecting…" : (isSignUp ? "Create Account" : "Sign In"))
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(email.isEmpty || password.isEmpty || store.authBusy)
                    } header: {
                        Text("Customer Access")
                    } footer: {
                        Text("By creating an account you agree to our Terms of Service (symoneural.com/terms/) and Privacy Policy (symoneural.com/privacy/).")
                    }
                }

                Section("Server Host & Legal") {
                    TextField("Host", text: $store.host)
                        #if os(iOS)
                        .autocapitalization(.none)
                        .keyboardType(.URL)
                        #endif
                    Link("Terms & Refunds", destination: URL(string: "https://symoneural.com/terms/")!)
                    Link("Privacy & Tool Egress", destination: URL(string: "https://symoneural.com/privacy/")!)
                }
            }
            .navigationTitle("Account")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }
}
