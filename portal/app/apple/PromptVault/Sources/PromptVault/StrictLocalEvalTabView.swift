// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import PromptVaultCore
import SymonKit

struct StrictLocalEvalTabView: View {
    @Bindable var store: PromptVaultAppStore
    @State private var evalOutput: String = ""
    @State private var evalError: String?
    @State private var isRunning: Bool = false
    @State private var autoRedactBeforeEval: Bool = true

    var body: some View {
        let active = store.activeRecord
        let rawSystem = active?.renderedSystem() ?? ""
        let rawUser = active?.renderedUser() ?? ""
        let leaks = SecretLeakScanner.scan(rawSystem + "\n" + rawUser)

        NavigationStack {
            Form {
                Section("Strict-Local Security Gate") {
                    Toggle("Strict-Local Air-Gap Mode", isOn: $store.strictLocalMode)
                        .tint(PromptTheme.green)
                    Toggle("Auto-Redact Secrets Before Eval", isOn: $autoRedactBeforeEval)
                        .tint(PromptTheme.amber)

                    if store.strictLocalMode {
                        Label(
                            "Network calls are blocked. Disable Strict-Local only when evaluating against your trusted local or SymonStack 27B endpoint.",
                            systemImage: "lock.shield.fill"
                        )
                        .font(.caption)
                        .foregroundStyle(PromptTheme.green)
                    } else if !leaks.isEmpty {
                        Label(
                            "\(leaks.count) sensitive pattern(s) found in active prompt. Auto-redaction is \(autoRedactBeforeEval ? "ON" : "OFF").",
                            systemImage: "exclamationmark.triangle.fill"
                        )
                        .font(.caption)
                        .foregroundStyle(PromptTheme.amber)
                    }
                }

                Section("Optional Symon 27B Evaluation (SymonKit)") {
                    TextField("Symon Host", text: $store.symonHost)
                        .autocorrectionDisabled()
                    TextField("Model ID", text: $store.symonModelID)
                        .font(.body.monospaced())
                        .autocorrectionDisabled()
                    SecureField("Optional Bearer Token", text: $store.symonToken)

                    Button {
                        Task { await runSymonEval() }
                    } label: {
                        HStack {
                            Label("Run Symon 27B Evaluation", systemImage: "play.circle.fill")
                            if isRunning {
                                Spacer()
                                ProgressView()
                            }
                        }
                    }
                    .disabled(store.strictLocalMode || isRunning || active == nil)
                    .foregroundStyle(store.strictLocalMode ? .secondary : PromptTheme.green)

                    if let evalError {
                        Text(evalError)
                            .font(.caption)
                            .foregroundStyle(PromptTheme.amber)
                    }
                }

                if !evalOutput.isEmpty {
                    Section("Symon 27B Response") {
                        Text(evalOutput)
                            .font(.callout.monospaced())
                            .textSelection(.enabled)
                    }
                }

                Section("Vault Export & Appearance") {
                    Toggle("Editorial Dark Mode", isOn: $store.darkMode)
                    let md = PromptVaultStore.exportMarkdown(store.records)
                    ShareLink(item: md, subject: Text("PromptVault Offline Export")) {
                        Label("Export Full Vault as Markdown", systemImage: "square.and.arrow.up")
                    }
                }
            }
            .navigationTitle("Strict-Local Eval")
        }
    }

    private func runSymonEval() async {
        guard !store.strictLocalMode, !isRunning, let active = store.activeRecord else { return }
        isRunning = true
        evalError = nil
        defer { isRunning = false }

        let renderedSystem = active.renderedSystem()
        let renderedUser = active.renderedUser()
        let finalSystem = autoRedactBeforeEval ? SecretLeakScanner.redact(renderedSystem) : renderedSystem
        let finalUser = autoRedactBeforeEval ? SecretLeakScanner.redact(renderedUser) : renderedUser

        do {
            let tok = store.symonToken.trimmingCharacters(in: .whitespacesAndNewlines)
            let client = try SymonAPIClient(
                host: store.symonHost,
                bearerToken: tok.isEmpty ? nil : tok
            )
            let model = store.symonModelID.trimmingCharacters(in: .whitespacesAndNewlines)
            let response = try await client.chatCompletion(
                model: model.isEmpty ? "symon" : model,
                messages: [
                    ChatCompletionMessage(role: .system, content: finalSystem),
                    ChatCompletionMessage(role: .user, content: finalUser),
                ],
                temperature: 0.2,
                maxTokens: store.expectedOutputTokens
            )
            evalOutput = response
        } catch {
            evalError = "Symon evaluation failed: \(error.localizedDescription)"
        }
    }
}
#endif
