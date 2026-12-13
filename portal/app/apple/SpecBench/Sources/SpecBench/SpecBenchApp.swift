// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import Observation
import SwiftUI
import SpecBenchCore
import SymonKit

enum SpecTheme {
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
public final class SpecBenchStore {
    public let notebook = SpecNotebookStore()
    public var entries: [SpecNotebookEntry] = []
    public var statusMessage: String?

    public var darkMode: Bool {
        didSet { UserDefaults.standard.set(darkMode, forKey: "specbench_dark_mode") }
    }
    public var symonHost: String {
        didSet { UserDefaults.standard.set(symonHost, forKey: "specbench_symon_host") }
    }
    public var symonToken: String {
        didSet { UserDefaults.standard.set(symonToken, forKey: "specbench_symon_token") }
    }

    public init() {
        if UserDefaults.standard.object(forKey: "specbench_dark_mode") == nil {
            self.darkMode = true
        } else {
            self.darkMode = UserDefaults.standard.bool(forKey: "specbench_dark_mode")
        }
        self.symonHost = UserDefaults.standard.string(forKey: "specbench_symon_host") ?? "https://symoneural.com"
        self.symonToken = UserDefaults.standard.string(forKey: "specbench_symon_token") ?? ""
        self.entries = notebook.loadAll()
    }

    public func logCalculation(module: String, input: String, output: String, note: String = "") {
        do {
            entries = try notebook.append(module: module, inputSummary: input, outputSummary: output, note: note)
            statusMessage = "Logged \(module) to Notebook"
        } catch {
            statusMessage = "Save error: \(error.localizedDescription)"
        }
    }

    public func deleteEntry(_ id: String) {
        if let updated = try? notebook.delete(id: id) {
            entries = updated
        }
    }
}

@main
struct SpecBenchApp: App {
    @State private var store = SpecBenchStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                UnitsTabView(store: store)
                    .tabItem { Label("Units", systemImage: "ruler") }

                FormulasTabView(store: store)
                    .tabItem { Label("Solvers", systemImage: "dial.high") }

                BitfieldAndRavenTabView(store: store)
                    .tabItem { Label("Bits & CAS", systemImage: "cpu") }

                NotebookTabView(store: store)
                    .tabItem { Label("Notebook", systemImage: "book.closed") }
            }
            .preferredColorScheme(store.darkMode ? .dark : .light)
            .tint(SpecTheme.amber)
        }
    }
}
#endif
