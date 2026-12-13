// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct PromptRevision: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public let timestamp: Date
    public let note: String
    public let systemPrompt: String
    public let userTemplate: String

    public init(
        id: String = UUID().uuidString,
        timestamp: Date = Date(),
        note: String,
        systemPrompt: String,
        userTemplate: String
    ) {
        self.id = id
        self.timestamp = timestamp
        self.note = note
        self.systemPrompt = systemPrompt
        self.userTemplate = userTemplate
    }
}

public struct PromptRecord: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public var title: String
    public var category: String
    public var systemPrompt: String
    public var userTemplate: String
    public var variableDefaults: [String: String]
    public var revisions: [PromptRevision]
    public var updatedAt: Date

    public init(
        id: String = UUID().uuidString,
        title: String,
        category: String = "Engineering",
        systemPrompt: String,
        userTemplate: String,
        variableDefaults: [String: String] = [:],
        revisions: [PromptRevision] = [],
        updatedAt: Date = Date()
    ) {
        self.id = id
        self.title = title
        self.category = category
        self.systemPrompt = systemPrompt
        self.userTemplate = userTemplate
        self.variableDefaults = variableDefaults
        self.revisions = revisions
        self.updatedAt = updatedAt
    }

    public var variables: [String] {
        PromptTemplateEngine.extractVariables(from: [systemPrompt, userTemplate])
    }

    public func renderedSystem(with overrides: [String: String] = [:]) -> String {
        let merged = variableDefaults.merging(overrides) { _, new in new }
        return PromptTemplateEngine.render(template: systemPrompt, values: merged)
    }

    public func renderedUser(with overrides: [String: String] = [:]) -> String {
        let merged = variableDefaults.merging(overrides) { _, new in new }
        return PromptTemplateEngine.render(template: userTemplate, values: merged)
    }
}

/// Offline file-backed JSON prompt vault with atomic writes and built-in starter templates.
public final class PromptVaultStore: Sendable {
    public let storageURL: URL

    public init(storageURL: URL? = nil) {
        if let storageURL {
            self.storageURL = storageURL
        } else {
            let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
                ?? URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            self.storageURL = docs.appendingPathComponent("promptvault_records.json")
        }
    }

    public static var starterRecords: [PromptRecord] {
        let now = Date()
        let securitySys = "You are a principal security reviewer auditing {{language}} code for auth bypasses, secret leaks, and injection vulnerabilities. Return concise findings with severity and minimal patch diffs."
        let securityUsr = "Repository: {{repo_name}}\nThreat Model: {{threat_model}}\n\nAudit the following diff:\n```{{language}}\n{{code_diff}}\n```"
        let securityRev1 = PromptRevision(
            timestamp: now.addingTimeInterval(-3600),
            note: "Initial baseline",
            systemPrompt: "You are a code reviewer auditing {{language}} code for bugs.",
            userTemplate: "Audit this diff for {{repo_name}}:\n```{{language}}\n{{code_diff}}\n```"
        )

        let briefSys = "You are an editorial technical writer. Distill internal notes into an executive brief without exposing credentials, customer PII, or internal hostnames."
        let briefUsr = "Audience: {{audience}}\nWord Limit: {{word_limit}}\n\nSource Notes:\n{{raw_notes}}"

        let sqlSys = "You are a PostgreSQL 17 reliability engineer. Check migrations for lock hazards, non-concurrent index builds, and backward-incompatible drops."
        let sqlUsr = "Service: {{service_name}}\nMax Downtime Budget: {{downtime_budget}}\n\nMigration SQL:\n```sql\n{{migration_sql}}\n```"

        return [
            PromptRecord(
                title: "Security Diff Auditor",
                category: "Security",
                systemPrompt: securitySys,
                userTemplate: securityUsr,
                variableDefaults: [
                    "language": "swift",
                    "repo_name": "SymonKit",
                    "threat_model": "Zero-trust mobile client with Strict-Local fallback",
                    "code_diff": "+ let client = try SymonAPIClient(host: host, bearerToken: token)",
                ],
                revisions: [securityRev1],
                updatedAt: now
            ),
            PromptRecord(
                title: "Executive Brief Redactor",
                category: "Writing",
                systemPrompt: briefSys,
                userTemplate: briefUsr,
                variableDefaults: [
                    "audience": "Engineering Leadership",
                    "word_limit": "180",
                    "raw_notes": "Q4 latency dropped 38% after migrating inference to local RTX 5070 Ti GGUF worker.",
                ],
                revisions: [],
                updatedAt: now.addingTimeInterval(-600)
            ),
            PromptRecord(
                title: "SQL Migration Lock Check",
                category: "Database",
                systemPrompt: sqlSys,
                userTemplate: sqlUsr,
                variableDefaults: [
                    "service_name": "ledger-api",
                    "downtime_budget": "0s (zero-downtime rolling deploy)",
                    "migration_sql": "CREATE INDEX CONCURRENTLY idx_ledger_created ON ledger_entries (created_at DESC);",
                ],
                revisions: [],
                updatedAt: now.addingTimeInterval(-1200)
            ),
        ]
    }

    public func loadAll() -> [PromptRecord] {
        guard FileManager.default.fileExists(atPath: storageURL.path) else {
            return Self.starterRecords
        }
        guard let data = try? Data(contentsOf: storageURL) else {
            return Self.starterRecords
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let decoded = try? decoder.decode([PromptRecord].self, from: data), !decoded.isEmpty else {
            return Self.starterRecords
        }
        return decoded
    }

    public func saveAll(_ records: [PromptRecord]) throws {
        let dir = storageURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(records)
        try data.write(to: storageURL, options: [.atomic])
    }

    @discardableResult
    public func upsert(_ record: PromptRecord) throws -> [PromptRecord] {
        var all = loadAll()
        var updated = record
        updated.updatedAt = Date()
        if let idx = all.firstIndex(where: { $0.id == updated.id }) {
            all[idx] = updated
        } else {
            all.insert(updated, at: 0)
        }
        try saveAll(all)
        return all
    }

    @discardableResult
    public func snapshotRevision(recordID: String, note: String) throws -> [PromptRecord] {
        var all = loadAll()
        guard let idx = all.firstIndex(where: { $0.id == recordID }) else { return all }
        let current = all[idx]
        let rev = PromptRevision(
            note: note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Snapshot" : note,
            systemPrompt: current.systemPrompt,
            userTemplate: current.userTemplate
        )
        all[idx].revisions.insert(rev, at: 0)
        all[idx].updatedAt = Date()
        try saveAll(all)
        return all
    }

    @discardableResult
    public func delete(id: String) throws -> [PromptRecord] {
        var all = loadAll()
        all.removeAll { $0.id == id }
        try saveAll(all)
        return all
    }

    public static func exportMarkdown(_ records: [PromptRecord]) -> String {
        var lines: [String] = [
            "# PromptVault Offline Export",
            "",
        ]
        for rec in records {
            lines.append("## \(rec.title) (`\(rec.category)`)")
            if !rec.variables.isEmpty {
                lines.append("- **Variables:** \(rec.variables.map { "`{{\($0)}}`" }.joined(separator: ", "))")
            }
            lines.append("- **Revisions Saved:** \(rec.revisions.count)")
            lines.append("")
            lines.append("### System Prompt")
            lines.append("```text")
            lines.append(rec.systemPrompt)
            lines.append("```")
            lines.append("")
            lines.append("### User Template")
            lines.append("```text")
            lines.append(rec.userTemplate)
            lines.append("```")
            lines.append("")
        }
        return lines.joined(separator: "\n")
    }
}
