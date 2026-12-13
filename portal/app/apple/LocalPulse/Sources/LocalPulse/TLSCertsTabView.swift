// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import LocalPulseCore

struct TLSCertsTabView: View {
    @State private var hostInput = "api.symoneural.com"
    @State private var commonName = "*.symoneural.com"
    @State private var sanCSV = "symoneural.com, *.symoneural.com"
    @State private var daysUntilExpiry = 45.0
    @State private var protocolVersion = "TLS 1.3"
    @State private var isSelfSigned = false

    private let presets = TLSCertificateEngine.sampleCertificates()

    private var customAssessment: TLSCertificateAssessment? {
        let now = Date()
        let fmt = ISO8601DateFormatter()
        let sans = sanCSV
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let cert = TLSCertificateInfo(
            commonName: commonName,
            issuer: isSelfSigned ? "Self-Signed / Internal CA" : "Let's Encrypt E6",
            subjectAlternativeNames: sans,
            notBeforeISO8601: fmt.string(from: now.addingTimeInterval(-30 * 86_400)),
            notAfterISO8601: fmt.string(from: now.addingTimeInterval(daysUntilExpiry * 86_400)),
            protocolVersion: protocolVersion,
            keyAlgorithm: "ECDSA P-256",
            isSelfSigned: isSelfSigned
        )
        return try? TLSCertificateEngine.assess(cert, forHost: hostInput, referenceDate: now)
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Certificate Posture Presets") {
                    ForEach(presets, id: \.cert.id) { item in
                        if let assessment = try? TLSCertificateEngine.assess(item.cert, forHost: item.host) {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(item.host)
                                        .font(.headline.monospaced())
                                    Spacer()
                                    Text(assessment.tier.rawValue)
                                        .font(.caption.weight(.semibold))
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 3)
                                        .background(PulseTheme.tierColor(assessment.tier).opacity(0.18), in: Capsule())
                                        .foregroundStyle(PulseTheme.tierColor(assessment.tier))
                                }
                                Text("\(item.cert.issuer) · \(item.cert.protocolVersion) · \(item.cert.keyAlgorithm)")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                Text(assessment.summaryLine)
                                    .font(.caption.monospacedDigit())
                                ForEach(assessment.warnings, id: \.self) { warning in
                                    Label(warning, systemImage: "exclamationmark.triangle.fill")
                                        .font(.caption2)
                                        .foregroundStyle(PulseTheme.amber)
                                }
                            }
                            .padding(.vertical, 4)
                        }
                    }
                }

                Section("Interactive TLS & SAN Evaluator") {
                    TextField("Target Hostname", text: $hostInput)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("Certificate Common Name", text: $commonName)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("SAN Entries (comma-separated)", text: $sanCSV)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Picker("Protocol", selection: $protocolVersion) {
                        Text("TLS 1.3").tag("TLS 1.3")
                        Text("TLS 1.2").tag("TLS 1.2")
                        Text("TLS 1.1 (Legacy)").tag("TLS 1.1")
                    }
                    Toggle("Self-Signed Certificate", isOn: $isSelfSigned)
                    VStack(alignment: .leading) {
                        Text("Expiry Offset: \(Int(daysUntilExpiry)) days")
                            .font(.caption.monospacedDigit())
                        Slider(value: $daysUntilExpiry, in: -10...120, step: 1)
                    }
                }

                if let assessment = customAssessment {
                    Section("Evaluation Result") {
                        LabeledContent("Severity Tier", value: assessment.tier.rawValue)
                            .foregroundStyle(PulseTheme.tierColor(assessment.tier))
                        LabeledContent("SAN / Host Match", value: assessment.hostnameMatches ? "Matched" : "Mismatch")
                        LabeledContent("Protocol Posture", value: assessment.isLegacyProtocol ? "Legacy Warning" : "Modern")
                        if assessment.warnings.isEmpty {
                            Label("No TLS warnings detected", systemImage: "checkmark.seal.fill")
                                .foregroundStyle(PulseTheme.emerald)
                        } else {
                            ForEach(assessment.warnings, id: \.self) { warning in
                                Label(warning, systemImage: "exclamationmark.triangle.fill")
                                    .font(.caption)
                                    .foregroundStyle(PulseTheme.amber)
                            }
                        }
                    }
                }
            }
            .navigationTitle("TLS Certificates")
        }
    }
}
#endif
