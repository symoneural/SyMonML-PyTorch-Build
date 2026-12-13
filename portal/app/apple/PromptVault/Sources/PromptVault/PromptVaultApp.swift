// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import Observation
import SwiftUI
import PromptVaultCore
import SymonKit

enum PromptTheme {
    static let bg = Color(red: SymonPalette.bgRGB.red, green: SymonPalette.bgRGB.green, blue: SymonPalette.bgRGB.blue)
    static let surface = Color(red: SymonPalette.surfaceRGB.red, green: SymonPalette.surfaceRGB.green, blue: SymonPalette.surfaceRGB.blue)
    static let elevated = Color(red: SymonPalette.surfaceElevatedRGB.red, green: SymonPalette.surfaceElevatedRGB.green, blue: SymonPalette.surfaceElevatedRGB.blue)
    static let fg = Color(red: SymonPalette.fgRGB.red, green: SymonPalette.fgRGB.green, blue: SymonPalette.fgRGB.blue)
    static let fgSecondary = Color(red: SymonPalette.fgSecondaryRGB.red, green: SymonPalette.fgSecondaryRGB.green, blue: SymonPalette.fgSecondaryRGB.blue)
    static let green = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    static let amber = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)
}

@MainActor
@Observable
public final class PromptVaultAppStore {
    public let vault = PromptVaultStore()
    public var records: [PromptRecord] = []
    public var selectedRecordID: String?
    public var statusMessage: String?

    public var expectedOutputTokens: Int = 512
    public var batchRuns: Int = 100

    public var darkMode: Bool {
        didSet { UserDefaults.standard.set(darkMode, forKey: "promptvault_dark_mode") }
    }
    public var strictLocalMode: Bool {
        didSet { UserDefaults.standard.set(strictLocalMode, forKey: "promptvault_strict_local") }
    }
    public var symonHost: String {
        didSet { UserDefaults.standard.set(symonHost, forKey: "promptvault_symon_host") }
    }
    public var symonToken: String {
        didSet { UserDefaults.standard.set(symonToken, forKey: "promptvault_symon_token") }
    }
    public var symonModelID: String {
        didSet { UserDefaults.standard.set(symonModelID, forKey: "promptvault_symon_model") }
    }

    public init() {
        if UserDefaults.standard.object(forKey: "promptvault_dark_mode") == nil {
            self.darkMode = true
        } else {
            self.darkMode = UserDefaults.standard.bool(forKey: "promptvault_dark_mode")
        }
        if UserDefaults.standard.object(forKey: "promptvault_strict_local") == nil {
            self.strictLocalMode = true
        } else {
            self.strictLocalMode = UserDefaults.standard.bool(forKey: "promptvault_strict_local")
        }
        self.symonHost = UserDefaults.standard.string(forKey: "promptvault_symon_host") ?? "https://symoneural.com"
        self.symonToken = UserDefaults.standard.string(forKey: "promptvault_symon_token") ?? ""
        self.symonModelID = UserDefaults.standard.string(forKey: "promptvault_symon_model") ?? "symon"
        let loaded = vault.loadAll()
        self.records = loaded
        self.selectedRecordID = loaded.first?.id
    }

    public var activeRecord: PromptRecord? {
        if let id = selectedRecordID, let found = records.first(where: { $0.id == id }) {
            return found
        }
        return records.first
    }

    public func saveRecord(_ record: PromptRecord) {
        do {
            records = try vault.upsert(record)
            selectedRecordID = record.id
            statusMessage = "Saved \"\(record.title)\" offline"
        } catch {
            statusMessage = "Save failed: \(error.localizedDescription)"
        }
    }

    public func createNewPrompt() -> PromptRecord {
        let created = PromptRecord(
            title: "Untitled Prompt",
            category: "Engineering",
            systemPrompt: "You are a concise technical assistant. Follow all constraints strictly.",
            userTemplate: "Task: {{task}}\nContext:\n{{context}}",
            variableDefaults: [
                "task": "Summarize architecture tradeoffs",
                "context": "Offline iOS app using Swift 6 and SymonKit",
            ]
        )
        saveRecord(created)
        return created
    }

    public func snapshotRevision(for recordID: String, note: String) {
        do {
            records = try vault.snapshotRevision(recordID: recordID, note: note)
            statusMessage = "Saved revision snapshot"
        } catch {
            statusMessage = "Snapshot failed: \(error.localizedDescription)"
        }
    }

    public func deleteRecord(id: String) {
        do {
            records = try vault.delete(id: id)
            if selectedRecordID == id {
                selectedRecordID = records.first?.id
            }
            statusMessage = "Deleted prompt from local vault"
        } catch {
            statusMessage = "Delete failed: \(error.localizedDescription)"
        }
    }
}

@main
struct PromptVaultApp: App {
    @State private var store = PromptVaultAppStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                VaultTabView(store: store)
                    .tabItem { Label("Vault", systemImage: "lock.doc") }

                TokenMatrixTabView(store: store)
                    .tabItem { Label("Cost Matrix", systemImage: "tablecells") }

                PromptDiffTabView(store: store)
                    .tabItem { Label("Diff", systemImage: "arrow.left.arrow.right.square") }

                StrictLocalEvalTabView(store: store)
                    .tabItem { Label("Symon Eval", systemImage: "cpu") }
            }
            .preferredColorScheme(store.darkMode ? .dark : .light)
            .tint(PromptTheme.amber)
        }
    }
}
#endif
