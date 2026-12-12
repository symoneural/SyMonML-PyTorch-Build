// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

public struct ContentView: View {
    @State private var host = "https://symoneural.com"
    @State private var units: [AppUnitSummary] = []
    @State private var errorText: String?
    @State private var isLoading = false

    private let bg = Color(red: SymonPalette.bgRGB.red, green: SymonPalette.bgRGB.green, blue: SymonPalette.bgRGB.blue)
    private let surface = Color(red: SymonPalette.surfaceRGB.red, green: SymonPalette.surfaceRGB.green, blue: SymonPalette.surfaceRGB.blue)
    private let fg = Color(red: SymonPalette.fgRGB.red, green: SymonPalette.fgRGB.green, blue: SymonPalette.fgRGB.blue)
    private let fgSecondary = Color(red: SymonPalette.fgSecondaryRGB.red, green: SymonPalette.fgSecondaryRGB.green, blue: SymonPalette.fgSecondaryRGB.blue)
    private let green = Color(red: SymonPalette.greenRGB.red, green: SymonPalette.greenRGB.green, blue: SymonPalette.greenRGB.blue)
    private let amber = Color(red: SymonPalette.amberRGB.red, green: SymonPalette.amberRGB.green, blue: SymonPalette.amberRGB.blue)

    public init() {}

    public var body: some View {
        NavigationStack {
            List {
                Section("SymonStack Host") {
                    TextField("Host", text: $host)
                    Button("Refresh Engine Apps") {
                        Task { await refresh() }
                    }
                    .disabled(isLoading)
                    .foregroundStyle(green)
                }
                .listRowBackground(surface)

                if let errorText {
                    Section("Status") {
                        Text(errorText).foregroundStyle(amber)
                    }
                    .listRowBackground(surface)
                }

                Section("Engine Modules (\(units.count))") {
                    ForEach(units) { unit in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Image(systemName: (unit.ready ?? false) ? "checkmark.circle.fill" : "circle.dashed")
                                    .foregroundStyle((unit.ready ?? false) ? green : amber)
                                Text(unit.displayName).font(.headline).foregroundStyle(fg)
                            }
                            if let state = unit.state {
                                Text("State: \(state)").font(.caption).foregroundStyle(fgSecondary)
                            }
                            if let detail = unit.detail, !detail.isEmpty {
                                Text(detail).font(.caption2).foregroundStyle(fgSecondary)
                            }
                        }
                    }
                }
                .listRowBackground(surface)
            }
            .scrollContentBackground(.hidden)
            .background(bg)
            .navigationTitle("SymonSays")
            .tint(green)
            .preferredColorScheme(.dark)
            .task { await refresh() }
        }
    }

    @MainActor
    private func refresh() async {
        isLoading = true
        errorText = nil
        defer { isLoading = false }
        do {
            let client = try SymonAPIClient(host: host)
            let catalog = try await client.fetchApps()
            units = catalog.units
        } catch {
            errorText = String(describing: error)
        }
    }
}
