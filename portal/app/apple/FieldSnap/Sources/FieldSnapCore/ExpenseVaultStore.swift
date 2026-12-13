// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum ExpenseCategory: String, CaseIterable, Codable, Sendable, Identifiable {
    case travel
    case lodging
    case meals
    case shipping
    case inventory
    case packaging
    case supplies
    case fees
    case other

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .travel: return "Travel"
        case .lodging: return "Lodging"
        case .meals: return "Meals"
        case .shipping: return "Shipping"
        case .inventory: return "Inventory"
        case .packaging: return "Packaging"
        case .supplies: return "Supplies"
        case .fees: return "Marketplace Fees"
        case .other: return "Other"
        }
    }

    public var sfSymbol: String {
        switch self {
        case .travel: return "airplane"
        case .lodging: return "bed.double"
        case .meals: return "fork.knife"
        case .shipping: return "shippingbox"
        case .inventory: return "tag"
        case .packaging: return "archivebox"
        case .supplies: return "wrench.and.screwdriver"
        case .fees: return "percent"
        case .other: return "doc.text"
        }
    }
}

public struct ExpenseEntry: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public let createdAt: Date
    public var expenseDate: Date
    public var title: String
    public var merchant: String
    public var category: ExpenseCategory
    public var amount: Double
    public var currency: String
    public var tripOrListingTag: String
    public var receiptFilename: String?
    public var receiptScrubbed: Bool
    public var notes: String
    public var isReimbursable: Bool

    public init(
        id: String = UUID().uuidString,
        createdAt: Date = Date(),
        expenseDate: Date = Date(),
        title: String,
        merchant: String,
        category: ExpenseCategory,
        amount: Double,
        currency: String = "USD",
        tripOrListingTag: String = "",
        receiptFilename: String? = nil,
        receiptScrubbed: Bool = false,
        notes: String = "",
        isReimbursable: Bool = true
    ) {
        self.id = id
        self.createdAt = createdAt
        self.expenseDate = expenseDate
        self.title = title
        self.merchant = merchant
        self.category = category
        self.amount = amount
        self.currency = currency.uppercased()
        self.tripOrListingTag = tripOrListingTag
        self.receiptFilename = receiptFilename
        self.receiptScrubbed = receiptScrubbed
        self.notes = notes
        self.isReimbursable = isReimbursable
    }
}

public struct CurrencyTotal: Identifiable, Codable, Sendable, Equatable {
    public var id: String { currency }
    public let currency: String
    public let total: Double
    public let reimbursableTotal: Double
    public let count: Int
}

public struct ExpenseVaultSummary: Sendable, Equatable {
    public let totalEntries: Int
    public let scrubbedReceiptCount: Int
    public let currencyTotals: [CurrencyTotal]
    public let categoryCounts: [ExpenseCategory: Int]
}

/// Persistent offline JSON expense vault with RFC 4180 CSV and Markdown report exporters.
public final class ExpenseVaultStore: Sendable {
    public let fileURL: URL

    public init(fileURL: URL? = nil) {
        if let custom = fileURL {
            self.fileURL = custom
        } else {
            let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? FileManager.default.temporaryDirectory
            self.fileURL = base
                .appendingPathComponent("FieldSnap", isDirectory: true)
                .appendingPathComponent("expenses.json")
        }
    }

    public func loadAll() -> [ExpenseEntry] {
        guard let data = try? Data(contentsOf: fileURL) else {
            return []
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return (try? decoder.decode([ExpenseEntry].self, from: data)) ?? []
    }

    @discardableResult
    public func saveAll(_ entries: [ExpenseEntry]) throws -> [ExpenseEntry] {
        let dir = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(entries)
        try data.write(to: fileURL, options: [.atomic])
        return entries
    }

    @discardableResult
    public func add(_ entry: ExpenseEntry) throws -> [ExpenseEntry] {
        var list = loadAll()
        list.insert(entry, at: 0)
        return try saveAll(list)
    }

    @discardableResult
    public func delete(id: String) throws -> [ExpenseEntry] {
        var list = loadAll()
        list.removeAll { $0.id == id }
        return try saveAll(list)
    }

    @discardableResult
    public func toggleReimbursable(id: String) throws -> [ExpenseEntry] {
        var list = loadAll()
        if let idx = list.firstIndex(where: { $0.id == id }) {
            list[idx].isReimbursable.toggle()
        }
        return try saveAll(list)
    }

    public static func filter(
        _ entries: [ExpenseEntry],
        query: String = "",
        category: ExpenseCategory? = nil,
        currency: String? = nil
    ) -> [ExpenseEntry] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return entries.filter { entry in
            if let cat = category, entry.category != cat {
                return false
            }
            if let cur = currency, !cur.isEmpty, entry.currency.caseInsensitiveCompare(cur) != .orderedSame {
                return false
            }
            if q.isEmpty {
                return true
            }
            return entry.title.lowercased().contains(q)
                || entry.merchant.lowercased().contains(q)
                || entry.tripOrListingTag.lowercased().contains(q)
                || entry.notes.lowercased().contains(q)
                || entry.category.displayName.lowercased().contains(q)
        }
    }

    public static func summarize(_ entries: [ExpenseEntry]) -> ExpenseVaultSummary {
        var byCurrency: [String: (total: Double, reimbursable: Double, count: Int)] = [:]
        var byCategory: [ExpenseCategory: Int] = [:]
        var scrubbed = 0

        for e in entries {
            var bucket = byCurrency[e.currency] ?? (0, 0, 0)
            bucket.total += e.amount
            if e.isReimbursable {
                bucket.reimbursable += e.amount
            }
            bucket.count += 1
            byCurrency[e.currency] = bucket

            byCategory[e.category, default: 0] += 1
            if e.receiptScrubbed {
                scrubbed += 1
            }
        }

        let currencyTotals = byCurrency
            .map { CurrencyTotal(currency: $0.key, total: $0.value.total, reimbursableTotal: $0.value.reimbursable, count: $0.value.count) }
            .sorted { $0.currency < $1.currency }

        return ExpenseVaultSummary(
            totalEntries: entries.count,
            scrubbedReceiptCount: scrubbed,
            currencyTotals: currencyTotals,
            categoryCounts: byCategory
        )
    }

    public static func exportCSV(_ entries: [ExpenseEntry]) -> String {
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier: "en_US_POSIX")
        fmt.timeZone = TimeZone(secondsFromGMT: 0)
        fmt.dateFormat = "yyyy-MM-dd"

        var lines: [String] = [
            "Date,Title,Merchant,Category,Amount,Currency,TripOrListing,Reimbursable,ReceiptScrubbed,Notes"
        ]

        for e in entries {
            let fields: [String] = [
                fmt.string(from: e.expenseDate),
                e.title,
                e.merchant,
                e.category.displayName,
                String(format: "%.2f", e.amount),
                e.currency,
                e.tripOrListingTag,
                e.isReimbursable ? "Yes" : "No",
                e.receiptScrubbed ? "Yes" : "No",
                e.notes
            ]
            lines.append(fields.map(csvEscape).joined(separator: ","))
        }

        return lines.joined(separator: "\n") + "\n"
    }

    public static func exportMarkdown(_ entries: [ExpenseEntry]) -> String {
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier: "en_US_POSIX")
        fmt.timeZone = TimeZone(secondsFromGMT: 0)
        fmt.dateFormat = "yyyy-MM-dd"

        var lines: [String] = [
            "# FieldSnap Offline Expense Report",
            "",
            "| Date | Title | Merchant | Category | Amount | Tag | Scrubbed |",
            "| --- | --- | --- | --- | ---: | --- | --- |"
        ]
        for e in entries {
            let amt = String(format: "%.2f %@", e.amount, e.currency)
            let safeTitle = e.title.replacingOccurrences(of: "|", with: "/")
            let safeMerchant = e.merchant.replacingOccurrences(of: "|", with: "/")
            let safeTag = e.tripOrListingTag.replacingOccurrences(of: "|", with: "/")
            lines.append("| \(fmt.string(from: e.expenseDate)) | \(safeTitle) | \(safeMerchant) | \(e.category.displayName) | \(amt) | \(safeTag) | \(e.receiptScrubbed ? "Yes" : "No") |")
        }

        let summary = summarize(entries)
        if !summary.currencyTotals.isEmpty {
            lines.append("")
            lines.append("## Totals")
            for c in summary.currencyTotals {
                lines.append(String(format: "- **%@:** %.2f (%d entries, %.2f reimbursable)", c.currency, c.total, c.count, c.reimbursableTotal))
            }
        }
        return lines.joined(separator: "\n") + "\n"
    }

    private static func csvEscape(_ field: String) -> String {
        if field.contains(",") || field.contains("\"") || field.contains("\n") || field.contains("\r") {
            return "\"" + field.replacingOccurrences(of: "\"", with: "\"\"") + "\""
        }
        return field
    }
}
