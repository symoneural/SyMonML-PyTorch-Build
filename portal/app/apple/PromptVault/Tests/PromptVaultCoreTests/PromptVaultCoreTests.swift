// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import XCTest
@testable import PromptVaultCore

final class PromptVaultCoreTests: XCTestCase {
    func testOfflineTokenEstimationAndCostMatrix() {
        let sys = "You are a strict security auditor for Swift 6 mobile applications."
        let usr = "Inspect this network client configuration and list any SSRF or credential leakage risks."

        let matrix = TokenCostEngine.costMatrix(
            systemPrompt: sys,
            userPrompt: usr,
            expectedOutputTokens: 512,
            batchRuns: 100
        )

        XCTAssertEqual(matrix.count, TokenCostEngine.defaultCatalog.count)
        guard let strictLocal = matrix.first(where: { $0.model.isStrictLocal }) else {
            XCTFail("Expected Strict-Local Symon model in default catalog")
            return
        }
        XCTAssertEqual(strictLocal.totalRunCostUSD, 0.0, accuracy: 1e-12)
        XCTAssertEqual(strictLocal.batchTotalCostUSD, 0.0, accuracy: 1e-12)
        XCTAssertGreaterThan(strictLocal.inputTokens, 16)
        XCTAssertFalse(strictLocal.exceedsContextWindow)

        guard let claude = matrix.first(where: { $0.model.id == "claude-3-7-sonnet" }) else {
            XCTFail("Expected Claude 3.7 Sonnet in default catalog")
            return
        }
        XCTAssertGreaterThan(claude.totalRunCostUSD, 0.0)
        XCTAssertEqual(claude.batchTotalCostUSD, claude.totalRunCostUSD * 100.0, accuracy: 1e-9)

        let markdown = TokenCostEngine.exportMatrixMarkdown(matrix)
        XCTAssertTrue(markdown.contains("Symon 27B (Strict-Local)"))
        XCTAssertTrue(markdown.contains("Claude 3.7 Sonnet"))
    }

    func testSecretLeakScannerDetectionAndRedaction() {
        let fakeApiKey = ["sk", "proj", "abc1234567890XYZ987654"].joined(separator: "-")
        let fakeAwsKey = "AKIA" + "IOSFODNN7EXAMPLE"
        let leakyPrompt = """
        Use key \(fakeApiKey) for staging.
        Contact alice.engineer@example.com or use \(fakeAwsKey).
        Header: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9
        """

        let findings = SecretLeakScanner.scan(leakyPrompt)
        XCTAssertGreaterThanOrEqual(findings.count, 4)

        let categories = Set(findings.map(\.category))
        XCTAssertTrue(categories.contains("OpenAI / Anthropic API Key"))
        XCTAssertTrue(categories.contains("Email Address"))
        XCTAssertTrue(categories.contains("AWS Access Key"))
        XCTAssertTrue(categories.contains("Bearer Token"))

        let redacted = SecretLeakScanner.redact(leakyPrompt)
        XCTAssertFalse(redacted.contains(fakeApiKey))
        XCTAssertFalse(redacted.contains("alice.engineer@example.com"))
        XCTAssertFalse(redacted.contains(fakeAwsKey))
        XCTAssertTrue(redacted.contains("[REDACTED_API_KEY]"))
        XCTAssertTrue(redacted.contains("[REDACTED_EMAIL]"))
        XCTAssertTrue(SecretLeakScanner.scan(redacted).isEmpty)
    }

    func testParameterizedTemplateExtractionAndRendering() {
        let sys = "Review {{language}} code for {{repo_name}}."
        let usr = "Focus on {{language}} concurrency in {{module_name}}."

        let vars = PromptTemplateEngine.extractVariables(from: [sys, usr])
        XCTAssertEqual(vars, ["language", "repo_name", "module_name"])

        let partialValues = ["language": "Swift 6", "repo_name": "PromptVault"]
        let missing = PromptTemplateEngine.missingVariables(in: [sys, usr], values: partialValues)
        XCTAssertEqual(missing, ["module_name"])

        let renderedSys = PromptTemplateEngine.render(template: sys, values: partialValues)
        let renderedUsr = PromptTemplateEngine.render(template: usr, values: partialValues)
        XCTAssertEqual(renderedSys, "Review Swift 6 code for PromptVault.")
        XCTAssertEqual(renderedUsr, "Focus on Swift 6 concurrency in {{module_name}}.")
    }

    func testPromptDiffEngineLCSAndTokenDeltas() {
        let v1 = """
        You are a helpful assistant.
        Summarize the report.
        Keep it brief.
        """
        let v2 = """
        You are a principal security auditor.
        Summarize the report.
        Include CVE severity and remediation steps.
        Keep it brief.
        """

        let report = PromptDiffEngine.diff(original: v1, revised: v2)
        XCTAssertEqual(report.removedCount, 1)
        XCTAssertEqual(report.addedCount, 2)
        XCTAssertEqual(report.unchangedCount, 2)
        XCTAssertEqual(report.modelDeltas.count, TokenCostEngine.defaultCatalog.count)

        guard let symonDelta = report.modelDeltas.first(where: { $0.model.id == "symon-27b-local" }) else {
            XCTFail("Expected Symon 27B delta")
            return
        }
        XCTAssertGreaterThan(symonDelta.tokenDelta, 0)
        XCTAssertEqual(symonDelta.inputCostDeltaUSD, 0.0, accuracy: 1e-12)
    }

    func testPromptVaultStorePersistenceRevisionsAndExport() throws {
        let tmpDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("promptvault-tests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: tmpDir) }

        let store = PromptVaultStore(storageURL: tmpDir.appendingPathComponent("vault.json"))
        let initial = store.loadAll()
        XCTAssertEqual(initial.count, 3)

        let custom = PromptRecord(
            title: "Offline Incident Triage",
            category: "SRE",
            systemPrompt: "Triage {{service}} outage.",
            userTemplate: "Logs:\n{{logs}}",
            variableDefaults: ["service": "gateway", "logs": "502 Bad Gateway"]
        )
        let afterInsert = try store.upsert(custom)
        XCTAssertTrue(afterInsert.contains(where: { $0.id == custom.id }))

        let afterSnap = try store.snapshotRevision(recordID: custom.id, note: "Initial SRE baseline")
        let reloaded = store.loadAll()
        let saved = reloaded.first(where: { $0.id == custom.id })
        XCTAssertEqual(saved?.revisions.count, 1)
        XCTAssertEqual(saved?.revisions.first?.note, "Initial SRE baseline")
        XCTAssertEqual(afterSnap.count, reloaded.count)

        let md = PromptVaultStore.exportMarkdown(reloaded)
        XCTAssertTrue(md.contains("Offline Incident Triage"))
        XCTAssertTrue(md.contains("`{{service}}`"))

        let afterDelete = try store.delete(id: custom.id)
        XCTAssertFalse(afterDelete.contains(where: { $0.id == custom.id }))
    }

    func testTokenizerDensityForCodeAndUnicode() {
        let prose = "The quick brown fox jumps over the lazy dog in the quiet morning forest."
        let code = "{\"a\":1,\"b\":[2,3,4],\"c\":{\"d\":\"e\",\"f\":true},\"g\":null,\"h\":0xFF}"
        let proseTok = TokenCostEngine.estimateTokens(for: prose, family: .openaiO200k)
        let codeTok = TokenCostEngine.estimateTokens(for: code, family: .openaiO200k)
        XCTAssertGreaterThan(codeTok, proseTok)

        let emptyTok = TokenCostEngine.estimateTokens(for: "   \n  ", family: .symonQwen)
        XCTAssertEqual(emptyTok, 0)
    }
}
