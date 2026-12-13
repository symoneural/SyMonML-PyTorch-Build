// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import SwiftUI
import Observation
import SigilCraftCore
import SymonKit

enum SigilCraftTheme {
    static let bg = Color(red: SymonPalette.bgRGB.red, green: SymonPalette.bgRGB.green, blue: SymonPalette.bgRGB.blue)
    static let surface = Color(red: SymonPalette.surfaceRGB.red, green: SymonPalette.surfaceRGB.green, blue: SymonPalette.surfaceRGB.blue)
    static let elevated = Color(red: SymonPalette.surfaceElevatedRGB.red, green: SymonPalette.surfaceElevatedRGB.green, blue: SymonPalette.surfaceElevatedRGB.blue)
    static let fg = Color(red: SymonPalette.fgRGB.red, green: SymonPalette.fgRGB.green, blue: SymonPalette.fgRGB.blue)
    static let fgSecondary = Color(red: SymonPalette.fgSecondaryRGB.red, green: SymonPalette.fgSecondaryRGB.green, blue: SymonPalette.fgSecondaryRGB.blue)
    static let green = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    static let amber = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)

    static func color(fromHex hex: String) -> Color {
        let cleaned = hex.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
        var int: UInt64 = 0
        Scanner(string: cleaned).scanHexInt64(&int)
        let r = Double((int >> 16) & 0xFF) / 255.0
        let g = Double((int >> 8) & 0xFF) / 255.0
        let b = Double(int & 0xFF) / 255.0
        return Color(red: r, green: g, blue: b)
    }
}

public enum AppAppearancePreference: String, CaseIterable, Identifiable {
    case dark
    case light
    case system

    public var id: String { rawValue }
    public var label: String { rawValue.capitalized }

    public var resolvedScheme: ColorScheme? {
        switch self {
        case .dark: return .dark
        case .light: return .light
        case .system: return nil
        }
    }
}

@MainActor
@Observable
public final class SigilCraftStore {
    public let vault = SigilVaultStore()
    public var items: [SigilVaultItem] = []
    public var design: SigilDesign = SigilDesign()
    public var statusBanner: String?

    public var appearance: AppAppearancePreference {
        didSet { UserDefaults.standard.set(appearance.rawValue, forKey: "sigilcraft_appearance") }
    }
    public var symonHost: String {
        didSet { UserDefaults.standard.set(symonHost, forKey: "sigilcraft_symon_host") }
    }
    public var symonToken: String {
        didSet { UserDefaults.standard.set(symonToken, forKey: "sigilcraft_symon_token") }
    }
    public var proUnlocked: Bool {
        didSet { UserDefaults.standard.set(proUnlocked, forKey: "sigilcraft_pro_unlocked") }
    }

    public init() {
        let appRaw = UserDefaults.standard.string(forKey: "sigilcraft_appearance") ?? "dark"
        self.appearance = AppAppearancePreference(rawValue: appRaw) ?? .dark
        self.symonHost = UserDefaults.standard.string(forKey: "sigilcraft_symon_host") ?? "https://symoneural.com"
        self.symonToken = UserDefaults.standard.string(forKey: "sigilcraft_symon_token") ?? ""
        self.proUnlocked = UserDefaults.standard.bool(forKey: "sigilcraft_pro_unlocked")

        var loaded = vault.loadAll()
        if loaded.isEmpty {
            loaded = SigilVaultStore.seededStarterItems()
            try? vault.saveAll(loaded)
        }
        self.items = loaded
    }

    public func reloadVault() {
        items = vault.loadAll()
    }

    public func saveCurrentDesignToVault() {
        do {
            let item = try vault.appendVectorSigil(design)
            items = vault.loadAll()
            statusBanner = "Saved '\(item.title)' offline to Vault"
        } catch {
            statusBanner = "Vault save error: \(error.localizedDescription)"
        }
    }

    public func saveCutoutToVault(title: String, matte: SigilMatteResult) {
        do {
            let item = try vault.appendCutoutSigil(title: title, matte: matte)
            items = vault.loadAll()
            statusBanner = "Saved transparent cutout '\(item.title)'"
        } catch {
            statusBanner = "Cutout save error: \(error.localizedDescription)"
        }
    }

    public func toggleFavorite(_ id: String) {
        if let updated = try? vault.toggleFavorite(id: id) {
            items = updated
        }
    }

    public func deleteItem(_ id: String) {
        if let updated = try? vault.delete(id: id) {
            items = updated
        }
    }
}

@main
struct SigilCraftApp: App {
    @State private var store = SigilCraftStore()

    var body: some Scene {
        WindowGroup {
            SigilCraftRootTabView(store: store)
                .preferredColorScheme(store.appearance.resolvedScheme)
                .tint(SigilCraftTheme.green)
        }
    }
}

struct SigilCraftRootTabView: View {
    @Bindable var store: SigilCraftStore

    var body: some View {
        TabView {
            CanvasStudioView(store: store)
                .tabItem {
                    Label("Studio", systemImage: "hexagon")
                }

            OfflineCutoutView(store: store)
                .tabItem {
                    Label("Cutout", systemImage: "scissors")
                }

            VaultAndCloudView(store: store)
                .tabItem {
                    Label("Vault", systemImage: "square.stack.3d.up")
                }
        }
    }
}
#endif
