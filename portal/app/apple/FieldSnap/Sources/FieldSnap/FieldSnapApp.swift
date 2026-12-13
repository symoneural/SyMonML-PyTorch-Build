// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import Observation
import SwiftUI
import FieldSnapCore
import SymonKit

enum FieldTheme {
    static let bgDark = Color(red: SymonPalette.bgRGB.red, green: SymonPalette.bgRGB.green, blue: SymonPalette.bgRGB.blue)
    static let surfaceDark = Color(red: SymonPalette.surfaceRGB.red, green: SymonPalette.surfaceRGB.green, blue: SymonPalette.surfaceRGB.blue)
    static let elevatedDark = Color(red: SymonPalette.surfaceElevatedRGB.red, green: SymonPalette.surfaceElevatedRGB.green, blue: SymonPalette.surfaceElevatedRGB.blue)
    static let fgDark = Color(red: SymonPalette.fgRGB.red, green: SymonPalette.fgRGB.green, blue: SymonPalette.fgRGB.blue)
    static let fgSecondary = Color(red: SymonPalette.fgSecondaryRGB.red, green: SymonPalette.fgSecondaryRGB.green, blue: SymonPalette.fgSecondaryRGB.blue)
    static let green = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    static let amber = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)
    static let danger = Color(red: 0.88, green: 0.30, blue: 0.28)
}

@MainActor
@Observable
public final class FieldSnapStore {
    public let expenseStore = ExpenseVaultStore()
    public var expenses: [ExpenseEntry] = []

    // Scrubber state
    public var activePhotoName: String = "sample_gps_listing.jpg"
    public var activeJPEGData: Data
    public var inspectionReport: ExifInspectionReport
    public var scrubOptions = ScrubOptions()
    public var lastScrubResult: ScrubResult?
    public var statusMessage: String?

    // Batch crop state
    public var sourceWidth: Int = 4032
    public var sourceHeight: Int = 3024
    public var selectedPresetIDs: Set<String> = ["marketplace_square", "marketplace_4x3", "print_4x6"]
    public var cropAnchor: CropAnchor = .center
    public var cropInsetPercent: Double = 0.0

    // Preferences
    public var darkMode: Bool {
        didSet { UserDefaults.standard.set(darkMode, forKey: "fieldsnap_dark_mode") }
    }

    public init() {
        if UserDefaults.standard.object(forKey: "fieldsnap_dark_mode") == nil {
            self.darkMode = true
        } else {
            self.darkMode = UserDefaults.standard.bool(forKey: "fieldsnap_dark_mode")
        }

        let sample = ExifScrubberEngine.syntheticSampleJPEG(includeGPS: true, includeXMP: true, includeICC: true)
        self.activeJPEGData = sample
        self.inspectionReport = ExifScrubberEngine.inspect(jpegData: sample)
        self.expenses = expenseStore.loadAll()
    }

    public func loadPhotoData(_ data: Data, filename: String, pixelWidth: Int? = nil, pixelHeight: Int? = nil) {
        activePhotoName = filename
        activeJPEGData = data
        lastScrubResult = nil
        inspectionReport = ExifScrubberEngine.inspect(jpegData: data)
        if let w = pixelWidth, let h = pixelHeight, w > 0, h > 0 {
            sourceWidth = w
            sourceHeight = h
        }
        statusMessage = "Loaded \(filename) (\(data.count) bytes)"
    }

    public func loadSampleGPSPhoto() {
        let sample = ExifScrubberEngine.syntheticSampleJPEG(includeGPS: true, includeXMP: true, includeICC: true)
        loadPhotoData(sample, filename: "sample_gps_listing.jpg", pixelWidth: 4032, pixelHeight: 3024)
        statusMessage = "Loaded built-in GPS sample photo for inspection."
    }

    public func runOneTapScrub() {
        do {
            let result = try ExifScrubberEngine.scrub(jpegData: activeJPEGData, options: scrubOptions)
            activeJPEGData = result.scrubbedData
            inspectionReport = result.afterReport
            lastScrubResult = result
            statusMessage = "Scrubbed \(result.removedSegments.count) metadata segment(s) (\(result.bytesRemoved) bytes removed)."
        } catch {
            statusMessage = "Scrub error: \(error.localizedDescription)"
        }
    }

    public func togglePreset(_ id: String) {
        if selectedPresetIDs.contains(id) {
            if selectedPresetIDs.count > 1 {
                selectedPresetIDs.remove(id)
            }
        } else {
            selectedPresetIDs.insert(id)
        }
    }

    public var currentBatchSpecs: [BatchCropSpec] {
        let active = AspectCropEngine.standardPresets.filter { selectedPresetIDs.contains($0.id) }
        return (try? AspectCropEngine.batchPlan(
            sourceWidth: sourceWidth,
            sourceHeight: sourceHeight,
            presets: active,
            anchor: cropAnchor,
            insetPercent: cropInsetPercent
        )) ?? []
    }

    public func addExpense(_ entry: ExpenseEntry) {
        do {
            expenses = try expenseStore.add(entry)
            statusMessage = "Saved expense: \(entry.title)"
        } catch {
            statusMessage = "Expense save error: \(error.localizedDescription)"
        }
    }

    public func deleteExpense(_ id: String) {
        if let updated = try? expenseStore.delete(id: id) {
            expenses = updated
        }
    }

    public func toggleReimbursable(_ id: String) {
        if let updated = try? expenseStore.toggleReimbursable(id: id) {
            expenses = updated
        }
    }
}

@main
struct FieldSnapApp: App {
    @State private var store = FieldSnapStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                ScrubberTabView(store: store)
                    .tabItem {
                        Label("EXIF Scrub", systemImage: "shield.lefthalf.filled")
                    }

                CropLabTabView(store: store)
                    .tabItem {
                        Label("Batch Crop", systemImage: "crop")
                    }

                ExpenseVaultTabView(store: store)
                    .tabItem {
                        Label("Expenses", systemImage: "list.bullet.rectangle.portrait")
                    }

                FieldSettingsTabView(store: store)
                    .tabItem {
                        Label("Privacy", systemImage: "lock.shield")
                    }
            }
            .preferredColorScheme(store.darkMode ? .dark : .light)
            .tint(FieldTheme.amber)
        }
    }
}

struct FieldSettingsTabView: View {
    @Bindable var store: FieldSnapStore

    var body: some View {
        NavigationStack {
            Form {
                Section("Appearance") {
                    Toggle("Dark Mode", isOn: $store.darkMode)
                        .accessibilityLabel("Toggle dark mode appearance")
                }

                Section("Default EXIF Scrub Policy") {
                    Toggle("Strip EXIF & GPS Coordinates", isOn: $store.scrubOptions.stripEXIF)
                    Toggle("Strip Adobe XMP Packets", isOn: $store.scrubOptions.stripXMP)
                    Toggle("Strip IPTC / Photoshop Tags", isOn: $store.scrubOptions.stripIPTC)
                    Toggle("Strip JPEG Comments", isOn: $store.scrubOptions.stripComments)
                    Toggle("Preserve ICC Color Profile", isOn: $store.scrubOptions.preserveColorProfile)
                }

                Section("Zero-Cloud Guarantee") {
                    LabeledContent("Network Calls", value: "0 (100% Offline)")
                    LabeledContent("Tracking & Analytics", value: "None")
                    LabeledContent("Bundle ID", value: "com.symonsays.fieldsnap")
                    LabeledContent("License", value: "Proprietary · $4.99 One-Time")
                }
            }
            .navigationTitle("Privacy & Settings")
        }
    }
}
#endif
