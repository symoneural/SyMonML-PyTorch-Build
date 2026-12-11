// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import XCTest
@testable import SymonKit
@testable import SymonInference

final class SymonKitTests: XCTestCase {
    func testNormalizedBaseURLLoopbackAndTLSDefaults() throws {
        XCTAssertEqual(
            try SymonEndpoints.normalizedBaseURL(from: "127.0.0.1:9100/").absoluteString,
            "http://127.0.0.1:9100"
        )
        XCTAssertEqual(
            try SymonEndpoints.normalizedBaseURL(from: "localhost:9100").absoluteString,
            "http://localhost:9100"
        )
        XCTAssertEqual(
            try SymonEndpoints.normalizedBaseURL(from: "symoneural.com/").absoluteString,
            "https://symoneural.com"
        )
        XCTAssertThrowsError(try SymonEndpoints.normalizedBaseURL(from: "   "))
        XCTAssertThrowsError(try SymonEndpoints.normalizedBaseURL(from: "ftp://symoneural.com"))
    }

    func testSSEDeltaParserExtractsTokensAndDone() {
        XCTAssertEqual(
            SSEDeltaParser.parseLine("data: {\"choices\":[{\"delta\":{\"content\":\"Symon \"}}]}"),
            .delta("Symon ")
        )
        XCTAssertEqual(
            SSEDeltaParser.parseLine("data: {\"choices\":[{\"text\":\"Coder\"}]}"),
            .delta("Coder")
        )
        XCTAssertEqual(SSEDeltaParser.parseLine("data: [DONE]"), .done)
        XCTAssertEqual(SSEDeltaParser.parseLine(": keepalive"), .ignored)
        XCTAssertEqual(SSEDeltaParser.parseLine("event: ping"), .ignored)
    }

    func testRavenCalcRequestEncodingAndResponseDecoding() throws {
        let req = RavenCalcRequest(operation: "differentiate", expression: "x**3*sin(x)", steps: true)
        let data = try JSONEncoder().encode(req)
        let obj = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(obj["operation"] as? String, "differentiate")
        XCTAssertEqual(obj["expression"] as? String, "x**3*sin(x)")
        XCTAssertEqual(obj["steps"] as? Bool, true)

        let sample = """
        {
          "schema": "ravencalc/result/v1",
          "ok": true,
          "input": {"text": "x**3*sin(x)", "latex": "x^{3} \\\\sin{\\\\left(x \\\\right)}", "tree": "Mul(...)"},
          "result": {"text": "x**3*cos(x) + 3*x**2*sin(x)", "latex": "x^{3} \\\\cos{\\\\left(x \\\\right)} + 3 x^{2} \\\\sin{\\\\left(x \\\\right)}", "tree": "Add(...)"},
          "exact": false,
          "note": "",
          "engine": "RavenCalc",
          "derivation": {
            "variable": "x",
            "rounds": [{"order": 1, "of": "x**3*sin(x)", "result": "x**3*cos(x) + 3*x**2*sin(x)", "steps": [{"rule": "Product rule", "at": "x**3*sin(x)", "gives": "x**3*cos(x) + 3*x**2*sin(x)"}]}],
            "truncated": false,
            "note": ""
          }
        }
        """.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(RavenCalcResponse.self, from: sample)
        XCTAssertTrue(decoded.ok)
        XCTAssertEqual(decoded.result.text, "x**3*cos(x) + 3*x**2*sin(x)")
        XCTAssertEqual(decoded.derivation?.rounds.first?.steps.first?.rule, "Product rule")
    }

    func testAPIClientBuildsAuthorizedRequests() {
        let client = SymonAPIClient(baseURL: SymonEndpoints.localEngineBaseURL, bearerToken: "tok_test")
        let req = client.makeURLRequest(path: "/api/ravencalc/compute", method: "POST", body: Data("{}".utf8))
        XCTAssertEqual(req.url?.absoluteString, "http://127.0.0.1:9100/api/ravencalc/compute")
        XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer tok_test")
        XCTAssertEqual(req.value(forHTTPHeaderField: "Content-Type"), "application/json")
    }

    @MainActor
    func testChatModelResetAndMessageShape() {
        let msg = Message(role: .assistant, text: "hello", streaming: true)
        XCTAssertEqual(msg.text, "hello")
        XCTAssertTrue(msg.streaming)

        let model = ChatModel(host: "127.0.0.1:9100")
        model.draft = "hello"
        model.messages.append(msg)
        model.errorText = "err"
        XCTAssertEqual(model.activeBackendLabel, "http://127.0.0.1:9100")
        model.reset()
        XCTAssertEqual(model.draft, "")
        XCTAssertNil(model.errorText)
        XCTAssertTrue(model.messages.isEmpty)
    }

    func testIdeAttachmentResponseDecoding() throws {
        let sample = """
        {
          "ok": true,
          "workspace_lock": {
            "locked": false,
            "active_job_id": "",
            "mode": "",
            "conversation_id": "",
            "requested_by": "",
            "started_utc": ""
          },
          "conversations": [
            {
              "id": "conv_9",
              "source": "cli",
              "resumable": true,
              "updated_utc": "2026-12-11T22:30:00Z",
              "transcript_bytes": 512,
              "preview": "[CLI] Check status"
            }
          ],
          "jobs": [
            {
              "id": "ide_1234",
              "prompt": "Check attached log",
              "conversation_id": "conv_9",
              "mode": "auto",
              "status": "completed",
              "attachments": [
                {
                  "id": "att_deadbeef1234",
                  "filename": "iphone_shot.png",
                  "mime_type": "image/png",
                  "size_bytes": 1024,
                  "rel_path": "engine/api/data/ide_attachments/att_deadbeef1234_iphone_shot.png",
                  "created_utc": "2026-12-11T22:30:00Z"
                }
              ]
            }
          ],
          "attachments": [
            {
              "id": "att_deadbeef1234",
              "filename": "iphone_shot.png",
              "mime_type": "image/png",
              "size_bytes": 1024,
              "created_utc": "2026-12-11T22:30:00Z"
            }
          ]
        }
        """.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(IdeStatusResponse.self, from: sample)
        XCTAssertTrue(decoded.ok)
        XCTAssertEqual(decoded.workspaceLock?.locked, false)
        XCTAssertEqual(decoded.conversations.first?.resumable, true)
        XCTAssertEqual(decoded.attachments?.first?.id, "att_deadbeef1234")
        XCTAssertEqual(decoded.jobs.first?.attachments?.first?.filename, "iphone_shot.png")
    }
}
