// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SigilCraftCore
import SymonKit

struct VaultAndCloudView: View {
    @Bindable var store: SigilCraftStore
    @State private var searchQuery = ""
    @State private var aiPrompt = "minimalist owl compass emblem, bold vector lines"
    @State private var aiBusy = false
    @State private var aiResultMessage: String?

    private var filteredItems: [SigilVaultItem] {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if q.isEmpty { return store.items }
        return store.items.filter { $0.title.lowercased().contains(q) }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Offline Sticker Vault (\(store.items.count))") {
                    if filteredItems.isEmpty {
                        Text("No saved stickers match '\(searchQuery)'.")
                            .font(.caption)
                            .foregroundStyle(SigilCraftTheme.fgSecondary)
                    } else {
                        ForEach(filteredItems) { item in
                            HStack(spacing: 12) {
                                if let d = item.design {
                                    SigilVectorPreview(design: d)
                                        .frame(width: 44, height: 44)
                                } else {
                                    Image(systemName: item.kind == .cloudAI ? "sparkles" : "scissors")
                                        .frame(width: 44, height: 44)
                                        .foregroundStyle(SigilCraftTheme.green)
                                }
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(item.title).font(.subheadline.weight(.medium))
                                    Text("\(item.kind.rawValue.uppercased()) · \(item.createdISO8601.prefix(10))")
                                        .font(.caption2.monospaced())
                                        .foregroundStyle(SigilCraftTheme.fgSecondary)
                                }
                                Spacer()
                                Button {
                                    store.toggleFavorite(item.id)
                                } label: {
                                    Image(systemName: item.isFavorite ? "star.fill" : "star")
                                        .foregroundStyle(item.isFavorite ? SigilCraftTheme.amber : SigilCraftTheme.fgSecondary)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel(item.isFavorite ? "Unfavorite \(item.title)" : "Favorite \(item.title)")
                            }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) {
                                    store.deleteItem(item.id)
                                } label: {
                                    Label("Delete", systemImage: "trash")
                                }
                            }
                            .onTapGesture {
                                if let d = item.design {
                                    store.design = d
                                    store.statusBanner = "Loaded '\(item.title)' into Studio"
                                }
                            }
                        }
                    }
                }

                Section("Appearance & Privacy") {
                    Picker("Theme", selection: $store.appearance) {
                        ForEach(AppAppearancePreference.allCases) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                    Text("Offline Vector Studio and Matte Cutout process 100% locally on your device. No analytics SDKs or mandatory login.")
                        .font(.caption)
                        .foregroundStyle(SigilCraftTheme.fgSecondary)
                }

                Section("Optional Symon Cloud AI Sigils") {
                    TextField("Symon Host", text: $store.symonHost)
                        .autocorrectionDisabled()
                    SecureField("Customer Bearer Token (Optional)", text: $store.symonToken)
                    TextField("AI Sigil Prompt", text: $aiPrompt)
                    Button {
                        Task { await runCloudSigilRender() }
                    } label: {
                        HStack {
                            Label("Generate via Symon Cloud Sigils", systemImage: "icloud.and.arrow.down")
                            if aiBusy {
                                Spacer()
                                ProgressView()
                            }
                        }
                    }
                    .disabled(aiBusy || store.symonToken.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                    if let msg = aiResultMessage {
                        Text(msg)
                            .font(.caption)
                            .foregroundStyle(SigilCraftTheme.amber)
                    }
                }
            }
            .searchable(text: $searchQuery, prompt: "Search Vault stickers")
            .navigationTitle("Vault & Settings")
        }
    }

    private func runCloudSigilRender() async {
        let trimmed = aiPrompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !aiBusy else { return }
        aiBusy = true
        defer { aiBusy = false }
        do {
            let client = try SymonAPIClient(
                host: store.symonHost,
                bearerToken: store.symonToken.trimmingCharacters(in: .whitespacesAndNewlines)
            )
            let res = try await client.renderSigil(prompt: trimmed, key: "green", size: 512, steps: 4)
            let item = SigilVaultItem(title: String(trimmed.prefix(32)), kind: .cloudAI, remoteURL: res.url)
            var current = store.vault.loadAll()
            current.insert(item, at: 0)
            try store.vault.saveAll(current)
            store.reloadVault()
            aiResultMessage = "Generated cloud sigil: \(res.url)"
        } catch {
            aiResultMessage = "Cloud render unavailable: \(error.localizedDescription)"
        }
    }
}
#endif
