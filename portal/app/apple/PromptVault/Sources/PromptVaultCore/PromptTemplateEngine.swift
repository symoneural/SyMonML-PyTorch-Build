// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

/// Deterministic parameterized `{{variable}}` prompt template extractor and renderer.
public enum PromptTemplateEngine {
    private static let placeholderPattern = #"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}"#

    /// Extracts unique variable names in first-appearance order across one or more template strings.
    public static func extractVariables(from templates: [String]) -> [String] {
        guard let regex = try? NSRegularExpression(pattern: placeholderPattern, options: []) else {
            return []
        }
        var seen = Set<String>()
        var ordered: [String] = []

        for template in templates {
            let ns = template as NSString
            let range = NSRange(location: 0, length: ns.length)
            for match in regex.matches(in: template, options: [], range: range) {
                guard match.numberOfRanges > 1 else { continue }
                let name = ns.substring(with: match.range(at: 1))
                if !name.isEmpty && seen.insert(name).inserted {
                    ordered.append(name)
                }
            }
        }
        return ordered
    }

    /// Renders a template by substituting `{{key}}` with provided non-empty values.
    /// Unbound variables remain intact as `{{key}}` so missing fields stay visibly auditable.
    public static func render(template: String, values: [String: String]) -> String {
        guard let regex = try? NSRegularExpression(pattern: placeholderPattern, options: []) else {
            return template
        }
        let ns = template as NSString
        let matches = regex.matches(in: template, options: [], range: NSRange(location: 0, length: ns.length))
        guard !matches.isEmpty else { return template }

        var output = template
        for match in matches.reversed() {
            guard match.numberOfRanges > 1,
                  let fullRange = Range(match.range, in: output),
                  let keyRange = Range(match.range(at: 1), in: output) else {
                continue
            }
            let key = String(output[keyRange])
            if let replacement = values[key], !replacement.isEmpty {
                output.replaceSubrange(fullRange, with: replacement)
            }
        }
        return output
    }

    /// Returns variables referenced in the templates that currently have empty or missing values.
    public static func missingVariables(in templates: [String], values: [String: String]) -> [String] {
        extractVariables(from: templates).filter { key in
            let val = values[key]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return val.isEmpty
        }
    }
}
