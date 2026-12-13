// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct SpecNotebookEntry: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let module: String
    public let inputSummary: String
    public let outputSummary: String
    public let note: String
    public let createdISO8601: String

    public init(
        id: String = UUID().uuidString,
        module: String,
        inputSummary: String,
        outputSummary: String,
        note: String = "",
        createdISO8601: String = ISO8601DateFormatter().string(from: Date())
    ) {
        self.id = id
        self.module = module
        self.inputSummary = inputSummary
        self.outputSummary = outputSummary
        self.note = note
        self.createdISO8601 = createdISO8601
    }
}

public final class SpecNotebookStore {
    public let fileURL: URL
    private let fm: FileManager

    public init(fileURL: URL? = nil, fileManager: FileManager = .default) {
        self.fm = fileManager
        if let fileURL {
            self.fileURL = fileURL
        } else {
            let base = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? fileManager.temporaryDirectory
            self.fileURL = base
                .appendingPathComponent("SpecBench", isDirectory: true)
                .appendingPathComponent("notebook.json", isDirectory: false)
        }
    }

    public func loadAll() -> [SpecNotebookEntry] {
        guard fm.fileExists(atPath: fileURL.path),
              let data = try? Data(contentsOf: fileURL),
              let entries = try? JSONDecoder().decode([SpecNotebookEntry].self, from: data) else {
            return []
        }
        return entries
    }

    @discardableResult
    public func append(module: String, inputSummary: String, outputSummary: String, note: String = "") throws -> [SpecNotebookEntry] {
        var current = loadAll()
        current.insert(
            SpecNotebookEntry(module: module, inputSummary: inputSummary, outputSummary: outputSummary, note: note),
            at: 0
        )
        try saveAll(current)
        return current
    }

    public func delete(id: String) throws -> [SpecNotebookEntry] {
        var current = loadAll()
        current.removeAll { $0.id == id }
        try saveAll(current)
        return current
    }

    public func saveAll(_ entries: [SpecNotebookEntry]) throws {
        try fm.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        try enc.encode(entries).write(to: fileURL, options: [.atomic])
    }

    public static func exportCSV(_ entries: [SpecNotebookEntry]) -> String {
        func esc(_ s: String) -> String {
            let clean = s.replacingOccurrences(of: "\"", with: "\"\"")
            return "\"\(clean)\""
        }
        var lines = ["created_utc,module,input_summary,output_summary,note"]
        for e in entries {
            lines.append([e.createdISO8601, e.module, e.inputSummary, e.outputSummary, e.note].map(esc).joined(separator: ","))
        }
        return lines.joined(separator: "\n") + "\n"
    }

    public static func exportMarkdown(_ entries: [SpecNotebookEntry]) -> String {
        var lines = [
            "# SpecBench Engineering Notebook",
            "",
            "| Timestamp | Module | Inputs | Result | Note |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for e in entries {
            let cleanIn = e.inputSummary.replacingOccurrences(of: "|", with: "/")
            let cleanOut = e.outputSummary.replacingOccurrences(of: "|", with: "/")
            let cleanNote = e.note.replacingOccurrences(of: "|", with: "/")
            lines.append("| \(e.createdISO8601) | \(e.module) | \(cleanIn) | \(cleanOut) | \(cleanNote) |")
        }
        return lines.joined(separator: "\n") + "\n"
    }
}
