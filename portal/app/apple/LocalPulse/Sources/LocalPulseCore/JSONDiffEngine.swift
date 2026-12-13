// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum JSONDiffChangeKind: String, Codable, Sendable, Equatable {
    case added = "Added"
    case removed = "Removed"
    case modified = "Modified"
}

public enum JSONDiffError: Error, LocalizedError, Equatable, Sendable {
    case invalidUTF8
    case malformedJSON(String)

    public var errorDescription: String? {
        switch self {
        case .invalidUTF8:
            return "Input could not be decoded as UTF-8."
        case .malformedJSON(let detail):
            return "Malformed JSON: \(detail)"
        }
    }
}

public struct JSONDiffEntry: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let path: String
    public let kind: JSONDiffChangeKind
    public let beforeValue: String?
    public let afterValue: String?

    public init(
        path: String,
        kind: JSONDiffChangeKind,
        beforeValue: String?,
        afterValue: String?
    ) {
        self.id = "\(kind.rawValue):\(path)"
        self.path = path
        self.kind = kind
        self.beforeValue = beforeValue
        self.afterValue = afterValue
    }
}

public struct JSONDiffReport: Codable, Equatable, Sendable {
    public let addedCount: Int
    public let removedCount: Int
    public let modifiedCount: Int
    public let unchangedCount: Int
    public let entries: [JSONDiffEntry]
    public let isIdentical: Bool
    public let markdownSummary: String
}

public struct JSONSnapshot: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let targetID: String
    public let label: String
    public let capturedISO8601: String
    public let rawJSON: String
    public let canonicalHash: String

    public init(
        id: String = UUID().uuidString,
        targetID: String,
        label: String,
        capturedISO8601: String = ISO8601DateFormatter().string(from: Date()),
        rawJSON: String,
        canonicalHash: String? = nil
    ) {
        self.id = id
        self.targetID = targetID
        self.label = label
        self.capturedISO8601 = capturedISO8601
        self.rawJSON = rawJSON
        let normalized = (try? JSONDiffEngine.canonicalPrettyJSON(rawJSON)) ?? rawJSON
        self.canonicalHash = canonicalHash ?? JSONDiffEngine.deterministicFNV1aHash(normalized)
    }
}

public enum JSONDiffEngine {
    public static func deterministicFNV1aHash(_ text: String) -> String {
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in text.utf8 {
            hash ^= UInt64(byte)
            hash &*= 0x100000001b3
        }
        return String(format: "%016llx", hash)
    }

    public static func canonicalPrettyJSON(_ jsonString: String) throws -> String {
        guard let data = jsonString.data(using: .utf8) else {
            throw JSONDiffError.invalidUTF8
        }
        let object: Any
        do {
            object = try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
        } catch {
            throw JSONDiffError.malformedJSON(error.localizedDescription)
        }
        guard JSONSerialization.isValidJSONObject(object) else {
            return formatScalar(object)
        }
        let encoded = try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
        guard let pretty = String(data: encoded, encoding: .utf8) else {
            throw JSONDiffError.invalidUTF8
        }
        return pretty
    }

    public static func flattenJSON(_ jsonString: String) throws -> [String: String] {
        guard let data = jsonString.data(using: .utf8) else {
            throw JSONDiffError.invalidUTF8
        }
        let root: Any
        do {
            root = try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
        } catch {
            throw JSONDiffError.malformedJSON(error.localizedDescription)
        }
        var out: [String: String] = [:]
        flatten(value: root, prefix: "$", into: &out)
        return out
    }

    public static func diff(baselineJSON: String, candidateJSON: String) throws -> JSONDiffReport {
        let baseMap = try flattenJSON(baselineJSON)
        let candMap = try flattenJSON(candidateJSON)

        let allKeys = Set(baseMap.keys).union(candMap.keys).sorted()
        var entries: [JSONDiffEntry] = []
        var added = 0
        var removed = 0
        var modified = 0
        var unchanged = 0

        for key in allKeys {
            let before = baseMap[key]
            let after = candMap[key]
            switch (before, after) {
            case (nil, let newVal?):
                added += 1
                entries.append(JSONDiffEntry(path: key, kind: .added, beforeValue: nil, afterValue: newVal))
            case (let oldVal?, nil):
                removed += 1
                entries.append(JSONDiffEntry(path: key, kind: .removed, beforeValue: oldVal, afterValue: nil))
            case (let oldVal?, let newVal?):
                if oldVal == newVal {
                    unchanged += 1
                } else {
                    modified += 1
                    entries.append(JSONDiffEntry(path: key, kind: .modified, beforeValue: oldVal, afterValue: newVal))
                }
            case (nil, nil):
                break
            }
        }

        var mdLines = [
            "### LocalPulse JSON Diff Summary",
            "- Added: \(added) · Modified: \(modified) · Removed: \(removed) · Unchanged: \(unchanged)",
        ]
        if entries.isEmpty {
            mdLines.append("- Status: Payloads are semantically identical.")
        } else {
            mdLines.append("")
            mdLines.append("| Path | Change | Before | After |")
            mdLines.append("| :--- | :--- | :--- | :--- |")
            for entry in entries {
                let b = (entry.beforeValue ?? "—").replacingOccurrences(of: "|", with: "/")
                let a = (entry.afterValue ?? "—").replacingOccurrences(of: "|", with: "/")
                mdLines.append("| `\(entry.path)` | \(entry.kind.rawValue) | `\(b)` | `\(a)` |")
            }
        }

        return JSONDiffReport(
            addedCount: added,
            removedCount: removed,
            modifiedCount: modified,
            unchangedCount: unchanged,
            entries: entries,
            isIdentical: entries.isEmpty,
            markdownSummary: mdLines.joined(separator: "\n") + "\n"
        )
    }

    private static func flatten(value: Any, prefix: String, into result: inout [String: String]) {
        if let dict = value as? [String: Any] {
            if dict.isEmpty {
                result[prefix] = "{}"
                return
            }
            for key in dict.keys.sorted() {
                let nextPath = "\(prefix).\(key)"
                if let child = dict[key] {
                    flatten(value: child, prefix: nextPath, into: &result)
                }
            }
        } else if let array = value as? [Any] {
            if array.isEmpty {
                result[prefix] = "[]"
                return
            }
            for (idx, item) in array.enumerated() {
                flatten(value: item, prefix: "\(prefix)[\(idx)]", into: &result)
            }
        } else {
            result[prefix] = formatScalar(value)
        }
    }

    private static func formatScalar(_ value: Any) -> String {
        if value is NSNull {
            return "null"
        }
        if let str = value as? String {
            return "\"\(str)\""
        }
        if let num = value as? NSNumber {
            #if canImport(Darwin)
            if CFGetTypeID(num) == CFBooleanGetTypeID() {
                return num.boolValue ? "true" : "false"
            }
            #else
            if type(of: num) == type(of: NSNumber(value: true)) {
                return num.boolValue ? "true" : "false"
            }
            #endif
            return num.stringValue
        }
        if let boolVal = value as? Bool {
            return boolVal ? "true" : "false"
        }
        return String(describing: value)
    }
}
