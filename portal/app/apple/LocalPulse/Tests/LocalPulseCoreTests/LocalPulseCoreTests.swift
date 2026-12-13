// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import XCTest
@testable import LocalPulseCore

final class LocalPulseCoreTests: XCTestCase {
    func testHostClassificationAndURLValidation() throws {
        XCTAssertEqual(EndpointProbeEngine.classifyHost("http://127.0.0.1:11434/api/tags"), .loopback)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("http://localhost:8080/health"), .loopback)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("https://192.168.1.42/healthz"), .privateLAN)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("http://10.0.4.12:9090/-/healthy"), .privateLAN)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("http://100.88.12.5:8000/v1/models"), .privateLAN)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("https://gpu.homelab.local/status"), .privateLAN)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("https://symoneural.com/api/health"), .publicInternet)
        XCTAssertEqual(EndpointProbeEngine.classifyHost("ftp://files.local/pub"), .invalid)

        XCTAssertThrowsError(try EndpointProbeEngine.validateURL("ftp://files.local/pub"))
        XCTAssertThrowsError(try EndpointProbeEngine.validateURL("not a url"))
    }

    func testLatencyPercentilesJitterAndHealthEvaluation() {
        let samples: [ProbeSample] = [
            ProbeSample(targetID: "t1", statusCode: 200, latencyMs: 10.0, payloadBytes: 120, health: .healthy),
            ProbeSample(targetID: "t1", statusCode: 200, latencyMs: 20.0, payloadBytes: 120, health: .healthy),
            ProbeSample(targetID: "t1", statusCode: 200, latencyMs: 30.0, payloadBytes: 120, health: .healthy),
            ProbeSample(targetID: "t1", statusCode: 200, latencyMs: 40.0, payloadBytes: 120, health: .healthy),
            ProbeSample(targetID: "t1", statusCode: 503, latencyMs: 100.0, payloadBytes: 0, health: .down, errorMessage: "HTTP 503"),
        ]

        let stats = EndpointProbeEngine.computeStatistics(from: samples)
        XCTAssertEqual(stats.sampleCount, 5)
        XCTAssertEqual(stats.healthyCount, 4)
        XCTAssertEqual(stats.uptimePercent, 80.0, accuracy: 1e-6)
        XCTAssertEqual(stats.minMs, 10.0, accuracy: 1e-6)
        XCTAssertEqual(stats.p50Ms, 30.0, accuracy: 1e-6)
        XCTAssertEqual(stats.maxMs, 100.0, accuracy: 1e-6)
        XCTAssertEqual(stats.meanMs, 40.0, accuracy: 1e-6)
        // Consecutive diffs: |20-10| + |30-20| + |40-30| + |100-40| = 10+10+10+60 = 90 / 4 = 22.5
        XCTAssertEqual(stats.jitterMs, 22.5, accuracy: 1e-6)

        XCTAssertEqual(
            EndpointProbeEngine.evaluateHealth(statusCode: 200, expectedStatus: 200, latencyMs: 80, warningLatencyMs: 200, errorMessage: nil),
            .healthy
        )
        XCTAssertEqual(
            EndpointProbeEngine.evaluateHealth(statusCode: 200, expectedStatus: 200, latencyMs: 320, warningLatencyMs: 200, errorMessage: nil),
            .degraded
        )
        XCTAssertEqual(
            EndpointProbeEngine.evaluateHealth(statusCode: 502, expectedStatus: 200, latencyMs: 45, warningLatencyMs: 200, errorMessage: nil),
            .down
        )
    }

    func testTLSCertificateAssessmentAndWildcardMatching() throws {
        let refDate = try XCTUnwrap(TLSCertificateEngine.parseISO8601("2026-06-01T00:00:00Z"))

        let healthyCert = TLSCertificateInfo(
            commonName: "*.symoneural.com",
            issuer: "Let's Encrypt E6",
            subjectAlternativeNames: ["symoneural.com", "*.symoneural.com"],
            notBeforeISO8601: "2026-05-01T00:00:00Z",
            notAfterISO8601: "2026-08-01T00:00:00Z",
            protocolVersion: "TLS 1.3",
            isSelfSigned: false
        )
        let healthy = try TLSCertificateEngine.assess(healthyCert, forHost: "api.symoneural.com", referenceDate: refDate)
        XCTAssertEqual(healthy.tier, .healthy)
        XCTAssertTrue(healthy.hostnameMatches)
        XCTAssertFalse(healthy.isLegacyProtocol)
        XCTAssertTrue(healthy.warnings.isEmpty)

        // Multi-level subdomain must NOT match single-label wildcard
        XCTAssertFalse(
            TLSCertificateEngine.matchesHostname(
                "a.b.symoneural.com",
                sanEntries: ["*.symoneural.com"],
                commonName: "*.symoneural.com"
            )
        )

        let criticalLegacyCert = TLSCertificateInfo(
            commonName: "nas.lan",
            issuer: "Self-Signed",
            subjectAlternativeNames: ["nas.lan"],
            notBeforeISO8601: "2026-01-01T00:00:00Z",
            notAfterISO8601: "2026-06-05T00:00:00Z",
            protocolVersion: "TLS 1.1",
            isSelfSigned: true
        )
        let critical = try TLSCertificateEngine.assess(criticalLegacyCert, forHost: "wrong.lan", referenceDate: refDate)
        XCTAssertEqual(critical.tier, .critical)
        XCTAssertFalse(critical.hostnameMatches)
        XCTAssertTrue(critical.isLegacyProtocol)
        XCTAssertGreaterThanOrEqual(critical.warnings.count, 3)

        XCTAssertThrowsError(try TLSCertificateEngine.assess(healthyCert, forHost: "", referenceDate: refDate))
    }

    func testJSONDiffEngineAddedModifiedRemovedAndCanonicalHash() throws {
        let baseline = """
        {"status":"ok","gpu":{"temp_c":58,"fan_pct":45},"models":["qwen3-14b"],"legacy":true}
        """
        let candidate = """
        {"models":["qwen3-14b","qwen4-35b"],"gpu":{"temp_c":64,"fan_pct":45},"status":"ok","queue":2}
        """

        let report = try JSONDiffEngine.diff(baselineJSON: baseline, candidateJSON: candidate)
        XCTAssertFalse(report.isIdentical)
        XCTAssertEqual(report.addedCount, 2)     // $.models[1], $.queue
        XCTAssertEqual(report.modifiedCount, 1)  // $.gpu.temp_c
        XCTAssertEqual(report.removedCount, 1)   // $.legacy
        XCTAssertTrue(report.markdownSummary.contains("$.gpu.temp_c"))

        // Key-order-independent semantic equality
        let reorderedBaseline = """
        {"legacy":true,"models":["qwen3-14b"],"gpu":{"fan_pct":45,"temp_c":58},"status":"ok"}
        """
        let sameReport = try JSONDiffEngine.diff(baselineJSON: baseline, candidateJSON: reorderedBaseline)
        XCTAssertTrue(sameReport.isIdentical)

        let snapA = JSONSnapshot(targetID: "t1", label: "A", rawJSON: baseline)
        let snapB = JSONSnapshot(targetID: "t1", label: "B", rawJSON: reorderedBaseline)
        XCTAssertEqual(snapA.canonicalHash, snapB.canonicalHash)

        XCTAssertThrowsError(try JSONDiffEngine.diff(baselineJSON: "{invalid", candidateJSON: "{}"))
    }

    func testWatchlistStorePersistenceAndExports() throws {
        let tmpFile = FileManager.default.temporaryDirectory
            .appendingPathComponent("LocalPulseStore-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: tmpFile) }

        let store = PulseWatchlistStore(fileURL: tmpFile)
        let target = EndpointTarget(id: "gpu-node", name: "RTX 5070 Ti Node", urlString: "http://192.168.1.50:8080/health")
        _ = try store.upsertTarget(target)
        let sample = ProbeSample(
            targetID: target.id,
            statusCode: 200,
            latencyMs: 14.5,
            payloadBytes: 256,
            health: .healthy
        )
        _ = try store.recordSample(sample)
        let snap = JSONSnapshot(targetID: target.id, label: "Baseline", rawJSON: "{\"ok\":true}")
        _ = try store.saveSnapshot(snap)

        let loaded = store.loadState()
        XCTAssertTrue(loaded.targets.contains(where: { $0.id == "gpu-node" }))
        XCTAssertEqual(loaded.samples.count, 1)
        XCTAssertEqual(loaded.snapshots.count, 1)

        let csv = PulseWatchlistStore.exportCSV(targets: loaded.targets, samples: loaded.samples)
        XCTAssertTrue(csv.contains("RTX 5070 Ti Node"))
        XCTAssertTrue(csv.contains("14.50"))

        let md = PulseWatchlistStore.exportMarkdown(targets: loaded.targets, samples: loaded.samples)
        XCTAssertTrue(md.contains("| RTX 5070 Ti Node | Healthy | 200 | 14.5 | 256 |"))
    }
}
