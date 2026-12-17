// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
#if canImport(AuthenticationServices) && canImport(UIKit)
import AuthenticationServices
import UIKit

@MainActor
private final class GitHubOAuthPresenter: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?

    func start(url: URL, callbackScheme: String) async throws -> URL {
        try await withCheckedThrowingContinuation { continuation in
            let authSession = ASWebAuthenticationSession(url: url, callbackURLScheme: callbackScheme) { callbackURL, error in
                self.session = nil
                if let error {
                    continuation.resume(throwing: error)
                } else if let callbackURL {
                    continuation.resume(returning: callbackURL)
                } else {
                    continuation.resume(throwing: NSError(domain: "SymonGitHubOAuth", code: -1, userInfo: [
                        NSLocalizedDescriptionKey: "GitHub sign-in returned no callback URL."
                    ]))
                }
            }
            authSession.presentationContextProvider = self
            authSession.prefersEphemeralWebBrowserSession = false
            self.session = authSession
            if !authSession.start() {
                self.session = nil
                continuation.resume(throwing: NSError(domain: "SymonGitHubOAuth", code: -2, userInfo: [
                    NSLocalizedDescriptionKey: "Unable to start GitHub sign-in session."
                ]))
            }
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let active = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        return active?.windows.first { $0.isKeyWindow } ?? active?.windows.first ?? ASPresentationAnchor()
    }
}
#endif

struct SettingsSheetView: View {
    @Bindable var store: SymonControlStore
    @Environment(\.dismiss) private var dismiss
    @State private var email = "gmcdonald@symoneural.com"
    @State private var password = ""
    @State private var showPassword = false
    @State private var busy = false
    #if canImport(AuthenticationServices) && canImport(UIKit)
    @State private var oauthPresenter = GitHubOAuthPresenter()
    #endif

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

                #if canImport(AuthenticationServices) && canImport(UIKit)
                Section("Sign In with GitHub (Recommended)") {
                    Button {
                        guard !busy, let url = store.githubOAuthStartURL() else { return }
                        busy = true
                        store.errorText = nil
                        Task {
                            defer { busy = false }
                            do {
                                let cb = try await oauthPresenter.start(url: url, callbackScheme: "symoncontrol")
                                let comps = URLComponents(url: cb, resolvingAgainstBaseURL: false)
                                if let err = comps?.queryItems?.first(where: { $0.name == "error" })?.value {
                                    store.errorText = "GitHub sign-in failed: \(err)"
                                    return
                                }
                                guard let code = comps?.queryItems?.first(where: { $0.name == "code" })?.value, !code.isEmpty else {
                                    store.errorText = "GitHub sign-in did not return an exchange code."
                                    return
                                }
                                if await store.signInWithOAuthCode(code) {
                                    dismiss()
                                }
                            } catch {
                                store.errorText = "GitHub sign-in cancelled or failed: \(error.localizedDescription)"
                            }
                        }
                    } label: {
                        Label(busy ? "Connecting GitHub…" : "Continue with GitHub", systemImage: "person.badge.key.fill")
                    }
                    .disabled(busy)
                }
                #endif

                Section("Email & Password Sign In") {
                    TextField("Owner Email", text: $email)
                        #if os(iOS)
                        .autocapitalization(.none)
                        .keyboardType(.emailAddress)
                        #endif
                    HStack {
                        if showPassword {
                            TextField("Password", text: $password)
                                #if os(iOS)
                                .autocapitalization(.none)
                                .disableAutocorrection(true)
                                #endif
                        } else {
                            SecureField("Password", text: $password)
                        }
                        Button(showPassword ? "Hide" : "Show") {
                            showPassword.toggle()
                        }
                        .font(.caption)
                        .buttonStyle(.borderless)
                    }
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

                Section("Bearer Admin Token (Optional)") {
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
