// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum TLSExpiryTier: String, Codable, Sendable, Equatable {
    case healthy = "Healthy"
    case warning = "Expiring Soon"
    case critical = "Critical"
    case expired = "Expired"
}

public enum TLSEvaluationError: Error, LocalizedError, Equatable, Sendable {
    case invalidTimestamp(String)
    case emptyHost

    public var errorDescription: String? {
        switch self {
        case .invalidTimestamp(let raw):
            return "Invalid ISO-8601 certificate timestamp: \(raw)"
        case .emptyHost:
            return "Hostname cannot be empty for TLS evaluation."
        }
    }
}

public struct TLSCertificateInfo: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public var commonName: String
    public var issuer: String
    public var subjectAlternativeNames: [String]
    public var notBeforeISO8601: String
    public var notAfterISO8601: String
    public var protocolVersion: String
    public var keyAlgorithm: String
    public var isSelfSigned: Bool

    public init(
        id: String = UUID().uuidString,
        commonName: String,
        issuer: String,
        subjectAlternativeNames: [String],
        notBeforeISO8601: String,
        notAfterISO8601: String,
        protocolVersion: String = "TLS 1.3",
        keyAlgorithm: String = "ECDSA P-256",
        isSelfSigned: Bool = false
    ) {
        self.id = id
        self.commonName = commonName
        self.issuer = issuer
        self.subjectAlternativeNames = subjectAlternativeNames
        self.notBeforeISO8601 = notBeforeISO8601
        self.notAfterISO8601 = notAfterISO8601
        self.protocolVersion = protocolVersion
        self.keyAlgorithm = keyAlgorithm
        self.isSelfSigned = isSelfSigned
    }
}

public struct TLSCertificateAssessment: Codable, Equatable, Sendable {
    public let host: String
    public let tier: TLSExpiryTier
    public let daysRemaining: Double
    public let isNotYetValid: Bool
    public let hostnameMatches: Bool
    public let isLegacyProtocol: Bool
    public let warnings: [String]
    public let summaryLine: String
}

public enum TLSCertificateEngine {
    public static func parseISO8601(_ value: String) -> Date? {
        let withFrac = ISO8601DateFormatter()
        withFrac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = withFrac.date(from: value) {
            return date
        }
        let standard = ISO8601DateFormatter()
        standard.formatOptions = [.withInternetDateTime]
        return standard.date(from: value)
    }

    public static func matchesHostname(
        _ host: String,
        sanEntries: [String],
        commonName: String
    ) -> Bool {
        let target = host.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !target.isEmpty else { return false }

        let candidates = sanEntries.isEmpty ? [commonName] : sanEntries
        for rawPattern in candidates {
            let pattern = rawPattern.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if pattern == target {
                return true
            }
            if pattern.hasPrefix("*.") {
                let suffix = String(pattern.dropFirst(2))
                guard !suffix.isEmpty, suffix.contains(".") else { continue }
                if target.hasSuffix("." + suffix) {
                    let prefix = target.dropLast(suffix.count + 1)
                    if !prefix.isEmpty && !prefix.contains(".") {
                        return true
                    }
                }
            }
        }
        return false
    }

    public static func assess(
        _ cert: TLSCertificateInfo,
        forHost host: String,
        referenceDate: Date = Date()
    ) throws -> TLSCertificateAssessment {
        let cleanHost = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanHost.isEmpty else {
            throw TLSEvaluationError.emptyHost
        }
        guard let notBefore = parseISO8601(cert.notBeforeISO8601) else {
            throw TLSEvaluationError.invalidTimestamp(cert.notBeforeISO8601)
        }
        guard let notAfter = parseISO8601(cert.notAfterISO8601) else {
            throw TLSEvaluationError.invalidTimestamp(cert.notAfterISO8601)
        }

        let secondsRemaining = notAfter.timeIntervalSince(referenceDate)
        let daysRemaining = secondsRemaining / 86_400.0
        let isNotYetValid = referenceDate < notBefore
        let hostnameMatches = matchesHostname(
            cleanHost,
            sanEntries: cert.subjectAlternativeNames,
            commonName: cert.commonName
        )

        let protoUpper = cert.protocolVersion.uppercased()
        let isLegacyProtocol = protoUpper.contains("1.0")
            || protoUpper.contains("1.1")
            || protoUpper.contains("SSL")

        let tier: TLSExpiryTier
        if daysRemaining <= 0 {
            tier = .expired
        } else if daysRemaining <= 7 {
            tier = .critical
        } else if daysRemaining <= 30 {
            tier = .warning
        } else {
            tier = .healthy
        }

        var warnings: [String] = []
        if isNotYetValid {
            warnings.append("Certificate is not yet valid (NotBefore is in the future).")
        }
        if tier == .expired {
            warnings.append("Certificate expired \(Int(abs(floor(daysRemaining))))d ago.")
        } else if tier == .critical {
            warnings.append("Certificate expires in \(Int(ceil(daysRemaining)))d — renew immediately.")
        } else if tier == .warning {
            warnings.append("Certificate expires in \(Int(ceil(daysRemaining)))d — schedule renewal.")
        }
        if !hostnameMatches {
            warnings.append("Hostname '\(cleanHost)' does not match certificate SAN/CN.")
        }
        if isLegacyProtocol {
            warnings.append("Legacy protocol '\(cert.protocolVersion)' detected; upgrade to TLS 1.3.")
        }
        if cert.isSelfSigned {
            warnings.append("Self-signed certificate (acceptable on private LAN, untrusted publicly).")
        }

        let daysLabel = daysRemaining <= 0
            ? "EXPIRED"
            : String(format: "%.0fd left", floor(daysRemaining))
        let summary = "\(cleanHost) · \(tier.rawValue) (\(daysLabel)) · \(cert.protocolVersion)"

        return TLSCertificateAssessment(
            host: cleanHost,
            tier: tier,
            daysRemaining: daysRemaining,
            isNotYetValid: isNotYetValid,
            hostnameMatches: hostnameMatches,
            isLegacyProtocol: isLegacyProtocol,
            warnings: warnings,
            summaryLine: summary
        )
    }

    public static func sampleCertificates(referenceDate: Date = Date()) -> [(host: String, cert: TLSCertificateInfo)] {
        let fmt = ISO8601DateFormatter()
        let past = fmt.string(from: referenceDate.addingTimeInterval(-45 * 86_400))
        return [
            (
                host: "api.symoneural.com",
                cert: TLSCertificateInfo(
                    id: "cert-symon-prod",
                    commonName: "*.symoneural.com",
                    issuer: "Let's Encrypt E6",
                    subjectAlternativeNames: ["symoneural.com", "*.symoneural.com"],
                    notBeforeISO8601: past,
                    notAfterISO8601: fmt.string(from: referenceDate.addingTimeInterval(62 * 86_400)),
                    protocolVersion: "TLS 1.3",
                    keyAlgorithm: "ECDSA P-256",
                    isSelfSigned: false
                )
            ),
            (
                host: "gpu.homelab.local",
                cert: TLSCertificateInfo(
                    id: "cert-homelab-lan",
                    commonName: "gpu.homelab.local",
                    issuer: "Homelab Internal CA",
                    subjectAlternativeNames: ["gpu.homelab.local", "192.168.1.42"],
                    notBeforeISO8601: past,
                    notAfterISO8601: fmt.string(from: referenceDate.addingTimeInterval(12 * 86_400)),
                    protocolVersion: "TLS 1.3",
                    keyAlgorithm: "RSA 2048",
                    isSelfSigned: true
                )
            ),
            (
                host: "legacy-nas.lan",
                cert: TLSCertificateInfo(
                    id: "cert-nas-critical",
                    commonName: "nas.lan",
                    issuer: "Self-Signed NAS",
                    subjectAlternativeNames: ["nas.lan"],
                    notBeforeISO8601: past,
                    notAfterISO8601: fmt.string(from: referenceDate.addingTimeInterval(3 * 86_400)),
                    protocolVersion: "TLS 1.1",
                    keyAlgorithm: "RSA 2048",
                    isSelfSigned: true
                )
            ),
        ]
    }
}
