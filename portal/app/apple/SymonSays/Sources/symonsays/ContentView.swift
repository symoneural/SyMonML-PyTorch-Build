// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

public struct ContentView: View {
    @State private var host = "https://symoneural.com"
    @State private var units: [AppUnitSummary] = []
    @State private var errorText: String?
    @State private var isLoading = false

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
                }

                if let errorText {
                    Section("Status") {
                        Text(errorText).foregroundStyle(.red)
                    }
                }

                Section("Engine Modules (\(units.count))") {
                    ForEach(units) { unit in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Image(systemName: (unit.ready ?? false) ? "checkmark.circle.fill" : "circle.dashed")
                                    .foregroundStyle((unit.ready ?? false) ? .green : .secondary)
                                Text(unit.displayName).font(.headline)
                            }
                            if let state = unit.state {
                                Text("State: \(state)").font(.caption).foregroundStyle(.secondary)
                            }
                            if let detail = unit.detail, !detail.isEmpty {
                                Text(detail).font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            .navigationTitle("SymonSays")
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
