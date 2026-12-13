// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct ProjectRollup: Equatable, Sendable, Identifiable {
    public var id: String { projectId }
    public let projectId: String
    public let projectName: String
    public let clientName: String
    public let sessionCount: Int
    public let rawActiveSeconds: Int
    public let billableSeconds: Int
    public let billableHours: Double
    public let hourlyRateCents: Int
    public let totalAmountCents: Int
    public let currencyCode: String
}

public struct ClientRollup: Equatable, Sendable, Identifiable {
    public var id: String { "\(clientName)::\(currencyCode)" }
    public let clientName: String
    public let projectCount: Int
    public let sessionCount: Int
    public let rawActiveSeconds: Int
    public let billableSeconds: Int
    public let billableHours: Double
    public let totalAmountCents: Int
    public let currencyCode: String
}

public struct LedgerSummary: Equatable, Sendable {
    public let totalSessions: Int
    public let billableSessions: Int
    public let totalActiveSeconds: Int
    public let totalBillableSeconds: Int
    public let totalBillableHours: Double
    public let totalBillableAmountCents: Int
    public let primaryCurrencyCode: String
    public let byClient: [ClientRollup]
    public let byProject: [ProjectRollup]
}

public enum FocusLedgerAnalytics {
    public static func summarize(
        entries: [FocusSessionEntry],
        rounding: RoundingIncrement = .none,
        clientFilter: String? = nil,
        billableOnly: Bool = false
    ) -> LedgerSummary {
        let filtered = entries.filter { entry in
            if billableOnly && !entry.billable { return false }
            if let clientFilter, !clientFilter.isEmpty, entry.clientName != clientFilter {
                return false
            }
            return true
        }

        var totalActive = 0
        var totalBillable = 0
        var totalAmount = 0
        var billableCount = 0

        var projectBuckets: [String: [FocusSessionEntry]] = [:]
        var clientBuckets: [String: [FocusSessionEntry]] = [:]

        for entry in filtered {
            totalActive += entry.activeSeconds
            if entry.billable {
                billableCount += 1
                totalBillable += entry.billableSeconds(rounding: rounding)
                totalAmount += entry.amountCents(rounding: rounding)
            }
            projectBuckets[entry.projectId, default: []].append(entry)
            let clientKey = "\(entry.clientName)::\(entry.currencyCode)"
            clientBuckets[clientKey, default: []].append(entry)
        }

        let byProject: [ProjectRollup] = projectBuckets.values.compactMap { list in
            guard let first = list.first else { return nil }
            let rawSecs = list.reduce(0) { $0 + $1.activeSeconds }
            let billSecs = list.reduce(0) { $0 + $1.billableSeconds(rounding: rounding) }
            let amount = list.reduce(0) { $0 + $1.amountCents(rounding: rounding) }
            return ProjectRollup(
                projectId: first.projectId,
                projectName: first.projectName,
                clientName: first.clientName,
                sessionCount: list.count,
                rawActiveSeconds: rawSecs,
                billableSeconds: billSecs,
                billableHours: Double(billSecs) / 3600.0,
                hourlyRateCents: first.hourlyRateCents,
                totalAmountCents: amount,
                currencyCode: first.currencyCode
            )
        }.sorted { lhs, rhs in
            if lhs.totalAmountCents != rhs.totalAmountCents {
                return lhs.totalAmountCents > rhs.totalAmountCents
            }
            return lhs.projectName.localizedCaseInsensitiveCompare(rhs.projectName) == .orderedAscending
        }

        let byClient: [ClientRollup] = clientBuckets.values.compactMap { list in
            guard let first = list.first else { return nil }
            let projectIds = Set(list.map(\.projectId))
            let rawSecs = list.reduce(0) { $0 + $1.activeSeconds }
            let billSecs = list.reduce(0) { $0 + $1.billableSeconds(rounding: rounding) }
            let amount = list.reduce(0) { $0 + $1.amountCents(rounding: rounding) }
            return ClientRollup(
                clientName: first.clientName,
                projectCount: projectIds.count,
                sessionCount: list.count,
                rawActiveSeconds: rawSecs,
                billableSeconds: billSecs,
                billableHours: Double(billSecs) / 3600.0,
                totalAmountCents: amount,
                currencyCode: first.currencyCode
            )
        }.sorted { lhs, rhs in
            if lhs.totalAmountCents != rhs.totalAmountCents {
                return lhs.totalAmountCents > rhs.totalAmountCents
            }
            return lhs.clientName.localizedCaseInsensitiveCompare(rhs.clientName) == .orderedAscending
        }

        let primaryCurrency = filtered.first?.currencyCode ?? "USD"
        return LedgerSummary(
            totalSessions: filtered.count,
            billableSessions: billableCount,
            totalActiveSeconds: totalActive,
            totalBillableSeconds: totalBillable,
            totalBillableHours: Double(totalBillable) / 3600.0,
            totalBillableAmountCents: totalAmount,
            primaryCurrencyCode: primaryCurrency,
            byClient: byClient,
            byProject: byProject
        )
    }

    public static func formatCurrency(cents: Int, currencyCode: String = "USD") -> String {
        let sign = cents < 0 ? "-" : ""
        let absCents = abs(cents)
        let whole = absCents / 100
        let frac = absCents % 100
        let symbol: String
        switch currencyCode.uppercased() {
        case "USD": symbol = "$"
        case "EUR": symbol = "€"
        case "GBP": symbol = "£"
        case "CAD": symbol = "CA$"
        case "AUD": symbol = "A$"
        default: symbol = "\(currencyCode.uppercased()) "
        }
        return String(format: "%@%@%d.%02d", sign, symbol, whole, frac)
    }
}

public enum FocusLedgerExporter {
    private static func isoUTC(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.string(from: date)
    }

    private static func dayUTC(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }

    private static func csvEscape(_ raw: String) -> String {
        let neutralized: String
        if let first = raw.first, ["=", "+", "-", "@"].contains(first) {
            neutralized = "'" + raw
        } else {
            neutralized = raw
        }
        let escaped = neutralized.replacingOccurrences(of: "\"", with: "\"\"")
        return "\"\(escaped)\""
    }

    private static func mdEscape(_ raw: String) -> String {
        raw
            .replacingOccurrences(of: "|", with: "/")
            .replacingOccurrences(of: "\n", with: " ")
    }

    public static func exportCSV(
        entries: [FocusSessionEntry],
        rounding: RoundingIncrement = .none,
        includeSummaryRow: Bool = true
    ) -> String {
        var lines = [
            "date_utc,started_utc,ended_utc,client,project,task,block_type,billable,raw_minutes,billed_hours,hourly_rate,amount,currency,tags,notes"
        ]

        let sorted = entries.sorted { $0.startedAt < $1.startedAt }
        for entry in sorted {
            let rawMinutes = String(format: "%.2f", Double(entry.activeSeconds) / 60.0)
            let billedHours = String(format: "%.2f", entry.billableHours(rounding: rounding))
            let rate = String(format: "%.2f", Double(entry.hourlyRateCents) / 100.0)
            let amount = String(format: "%.2f", Double(entry.amountCents(rounding: rounding)) / 100.0)
            let tags = entry.tags.joined(separator: ";")

            let row = [
                dayUTC(entry.startedAt),
                isoUTC(entry.startedAt),
                isoUTC(entry.endedAt),
                entry.clientName,
                entry.projectName,
                entry.taskTitle,
                entry.blockType.rawValue,
                entry.billable ? "true" : "false",
                rawMinutes,
                billedHours,
                rate,
                amount,
                entry.currencyCode,
                tags,
                entry.notes,
            ].map(csvEscape).joined(separator: ",")
            lines.append(row)
        }

        if includeSummaryRow {
            let summary = FocusLedgerAnalytics.summarize(entries: sorted, rounding: rounding)
            let totalRawMin = String(format: "%.2f", Double(summary.totalActiveSeconds) / 60.0)
            let totalBilledH = String(format: "%.2f", summary.totalBillableHours)
            let totalAmount = String(format: "%.2f", Double(summary.totalBillableAmountCents) / 100.0)
            let totalRow = [
                "TOTAL",
                "",
                "",
                "",
                "",
                "\(summary.totalSessions) sessions (\(summary.billableSessions) billable)",
                "",
                "",
                totalRawMin,
                totalBilledH,
                "",
                totalAmount,
                summary.primaryCurrencyCode,
                "",
                "Rounding: \(rounding.title)",
            ].map(csvEscape).joined(separator: ",")
            lines.append(totalRow)
        }

        return lines.joined(separator: "\n") + "\n"
    }

    public static func exportMarkdown(
        entries: [FocusSessionEntry],
        rounding: RoundingIncrement = .none,
        title: String = "FocusLedger Client Timesheet",
        invoiceReference: String? = nil
    ) -> String {
        let sorted = entries.sorted { $0.startedAt < $1.startedAt }
        let summary = FocusLedgerAnalytics.summarize(entries: sorted, rounding: rounding)

        var lines: [String] = ["# \(title)", ""]
        if let ref = invoiceReference, !ref.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            lines.append("- **Invoice Reference:** \(ref)")
        }
        lines.append("- **Rounding Policy:** \(rounding.title)")
        lines.append("- **Billable Hours:** \(String(format: "%.2f", summary.totalBillableHours)) h")
        lines.append("- **Total Billable Amount:** \(FocusLedgerAnalytics.formatCurrency(cents: summary.totalBillableAmountCents, currencyCode: summary.primaryCurrencyCode))")
        lines.append("")

        if !summary.byClient.isEmpty {
            lines.append("## Client Rollup")
            lines.append("")
            lines.append("| Client | Sessions | Billable Hours | Total |")
            lines.append("| :--- | ---: | ---: | ---: |")
            for client in summary.byClient {
                let hrs = String(format: "%.2f", client.billableHours)
                let amt = FocusLedgerAnalytics.formatCurrency(cents: client.totalAmountCents, currencyCode: client.currencyCode)
                lines.append("| \(mdEscape(client.clientName)) | \(client.sessionCount) | \(hrs) | \(amt) |")
            }
            lines.append("")
        }

        lines.append("## Itemized Time Blocks")
        lines.append("")
        lines.append("| Date (UTC) | Client | Project | Task | Billed (h) | Rate | Amount | Notes |")
        lines.append("| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- |")

        for entry in sorted {
            let hrs = String(format: "%.2f", entry.billableHours(rounding: rounding))
            let rate = FocusLedgerAnalytics.formatCurrency(cents: entry.hourlyRateCents, currencyCode: entry.currencyCode)
            let amt = entry.billable
                ? FocusLedgerAnalytics.formatCurrency(cents: entry.amountCents(rounding: rounding), currencyCode: entry.currencyCode)
                : "Non-billable"
            lines.append(
                "| \(dayUTC(entry.startedAt)) | \(mdEscape(entry.clientName)) | \(mdEscape(entry.projectName)) | \(mdEscape(entry.taskTitle)) | \(hrs) | \(rate) | \(amt) | \(mdEscape(entry.notes)) |"
            )
        }

        return lines.joined(separator: "\n") + "\n"
    }
}
