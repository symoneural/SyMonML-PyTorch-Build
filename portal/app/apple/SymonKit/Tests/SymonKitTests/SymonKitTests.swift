// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import XCTest
@testable import SymonKit
@testable import SymonInference

private final class MockSymonURLProtocol: URLProtocol {
    nonisolated(unsafe) static var handler: ((URLRequest) throws -> (Int, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler, let url = request.url else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        do {
            let (status, data) = try handler(request)
            let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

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
    func testChatModelResetAndMessageShape() async {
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

    func testOpsOverviewTelemetryAndSpecsDecoding() throws {
        let sample = """
        {
          "ok": true,
          "customer_chat_enabled": false,
          "gpu": {
            "available": true,
            "name": "NVIDIA GeForce RTX 5070 Ti",
            "utilization_pct": 100.0,
            "memory_used_mb": 14376.0,
            "memory_total_mb": 16303.0,
            "temperature_c": 76.0,
            "power_draw_w": 292.0,
            "power_limit_w": 330.0,
            "driver_version": "615.71.10",
            "cuda_version": "13.2",
            "pcie_gen": 3,
            "pcie_width": 8,
            "sm_count": 70,
            "sm_clock_mhz": 2565,
            "fan_pct": 36
          },
          "host": {
            "ram_used_gb": 81.8,
            "ram_total_gb": 94.1,
            "ram_available_gb": 12.3,
            "cpu_percent": 25.4,
            "cpu_model": "Intel(R) Core(TM) i9-10900KF CPU @ 3.70GHz",
            "cpu_cores": 20,
            "kernel": "7.1.13+deb14-amd64",
            "uptime_hr": 1.2
          },
          "gpu_compute_mode": {
            "available": true,
            "ok": true,
            "summary": "Saved config : COMPUTE"
          },
          "active_chat_model": {
            "backend": "cpp",
            "label": "Symon 27B",
            "build_note": "Apache-2.0 CPU"
          },
          "drives": [
            {
              "label": "/MinIO",
              "role": "minio_s3_nvme_store",
              "total_gb": 670.0,
              "used_gb": 0.1,
              "free_gb": 663.0,
              "pct_used": 0.1
            }
          ],
          "storage": {
            "minio_bucket": {
              "ok": true,
              "alias": "local",
              "bucket": "symon-model-training",
              "mountpoint": "/MinIO",
              "object_count": 0,
              "total_bytes": 0,
              "total_gib": 0.0,
              "stranded_precutover_store": {
                "exists": true,
                "store_id": "pre_cutover_local_backup",
                "bucket": "symon-model-training",
                "xl_meta_objects": 55,
                "total_bytes": 72372118407,
                "total_gib": 67.4,
                "status": "awaiting_verified_migration"
              }
            },
            "unsynchronized_artifacts": {
              "training_weights": {
                "total_count": 23,
                "total_gib": 0.6,
                "not_in_live_minio_count": 23,
                "not_in_live_minio_gib": 0.6
              }
            },
            "backups": {
              "snapshot_count": 4,
              "latest_snapshot_id": "snap_001",
              "latest_created_utc": "2026-12-13T00:00:00Z"
            },
            "symoncloud": {
              "dev_storage": {
                "remote": "symoncloud:SymonDev/",
                "catalog_count": 12
              },
              "personal_gdrive_bisync": {
                "mountpoint": "/SymonCloud",
                "separate_from_minio_and_dev": true,
                "free_gb": 141.0,
                "pct_used": 70.0
              }
            }
          }
        }
        """.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(AdminOpsOverviewResponse.self, from: sample)
        XCTAssertTrue(decoded.ok)
        XCTAssertEqual(decoded.gpu?.name, "NVIDIA GeForce RTX 5070 Ti")
        XCTAssertEqual(decoded.gpu?.memoryUsedMb, 14376.0)
        XCTAssertEqual(decoded.gpu?.driverVersion, "615.71.10")
        XCTAssertEqual(decoded.host?.ramAvailableGb, 12.3)
        XCTAssertEqual(decoded.host?.cpuCores, 20)
        XCTAssertEqual(decoded.activeChatModel?.label, "Symon 27B")
        XCTAssertEqual(decoded.drives?.first?.role, "minio_s3_nvme_store")
        XCTAssertEqual(decoded.storage?.minioBucket?.objectCount, 0)
        XCTAssertEqual(decoded.storage?.minioBucket?.strandedPrecutoverStore?.xlMetaObjects, 55)
        XCTAssertEqual(decoded.storage?.unsynchronizedArtifacts?.trainingWeights?.notInLiveMinioCount, 23)
        XCTAssertEqual(decoded.storage?.backups?.snapshotCount, 4)
        XCTAssertEqual(decoded.storage?.symoncloud?.devStorage?.catalogCount, 12)
        XCTAssertEqual(decoded.storage?.symoncloud?.personalGdriveBisync?.separateFromMinioAndDev, true)
    }

    func testTrainingMonitorResponseDecoding() throws {
        let sample = """
        {
          "ok": true,
          "is_training": true,
          "active_training_model_id": "symon-14b-coder",
          "active_training_models": ["symon-14b-coder"],
          "model": {
            "id": "symon-14b-coder",
            "name": "Symon-14B-Coder",
            "family": "SymonCoder",
            "status": "active_local",
            "enabled": true
          },
          "gpu": {
            "available": true,
            "name": "NVIDIA GeForce RTX 5070 Ti",
            "utilization_pct": 100.0,
            "memory_used_mb": 14394.0,
            "memory_total_mb": 16303.0,
            "vram_used_pct": 88.3,
            "temperature_c": 78.0,
            "power_draw_w": 294.0,
            "power_limit_w": 330.0,
            "sm_clock_mhz": 2917,
            "mem_clock_mhz": 13801,
            "fan_pct": 61,
            "pcie_gen": 3,
            "pcie_width": 8,
            "nvidia_smi_raw": "+ NVIDIA-SMI 615.71.10 +"
          },
          "host": {
            "ram_used_gb": 81.8,
            "ram_total_gb": 94.1,
            "ram_available_gb": 12.3,
            "cpu_percent": 25.3,
            "load_1m": 5.07,
            "uptime_hr": 0.6
          },
          "metrics": {
            "stage": "Rung E (symon-coder-e) | mode=train",
            "step": 685,
            "max_steps": 30000,
            "progress_pct": 2.3,
            "loss": 3.4544,
            "val_loss": 6.0794,
            "ppl": 436.8,
            "lr": "2.20e-04",
            "gnorm": 1.25,
            "tok_per_sec": 2374,
            "sec_per_step": 55.2,
            "vram_peak_gb": 12.65,
            "vram_reserved_gb": 13.62,
            "eta": "449.5h",
            "tokens_seen_m": 3.67,
            "adaptive": "mb=1 accum=32 gc=1 code=85% hard=4",
            "loss_history": [{"step": 680, "loss": 3.2755}, {"step": 685, "loss": 3.4544}],
            "eval_history": [{"step": 680, "val_loss": 6.0794, "ppl": 436.8, "tokens_seen_m": 3.67}]
          },
          "live_processes": [
            {"pid": 11202, "cpu_pct": 283.0, "mem_pct": 64.7, "is_watchdog": false, "cmd": "run_coder_rung.py"}
          ],
          "watchdog": {
            "pipeline": "coder_ladder_local_v1",
            "status": "running",
            "current_stage": "symon_coder_e_2960m",
            "latest_step": 685,
            "target_step": 30000,
            "stages": [{"name": "symon_coder_e_2960m", "kind": "train", "status": "running", "restarts": 0}]
          },
          "log_total_lines": 210,
          "log_text": "step 685/30000 | loss 3.4544"
        }
        """.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(TrainingMonitorResponse.self, from: sample)
        XCTAssertTrue(decoded.ok)
        XCTAssertEqual(decoded.isTraining, true)
        XCTAssertEqual(decoded.metrics?.step, 685)
        XCTAssertEqual(decoded.metrics?.lossHistory?.count, 2)
        XCTAssertEqual(decoded.metrics?.evalHistory?.first?.ppl, 436.8)
        XCTAssertEqual(decoded.liveProcesses?.first?.pid, 11202)
        XCTAssertEqual(decoded.gpu?.nvidiaSmiRaw, "+ NVIDIA-SMI 615.71.10 +")
    }

    func testDualTransportSwitchAndLocalStdioProfile() async throws {
        #if os(macOS) || os(Linux)
        var stackRoot = URL(fileURLWithPath: "/home/google/SymonStack")
        var cursor = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        for _ in 0..<8 {
            if FileManager.default.fileExists(atPath: cursor.appendingPathComponent("engine/api/stdio_server.py").path) {
                stackRoot = cursor
                break
            }
            cursor = cursor.deletingLastPathComponent()
        }
        let client = SymonDualTransportClient(
            mode: .stdio,
            httpBaseURL: URL(string: "http://127.0.0.1:8000")!,
            stackRoot: stackRoot
        )
        defer { client.close() }
        XCTAssertEqual(client.mode, .stdio)
        client.setMode(.http)
        XCTAssertEqual(client.mode, .http)
        client.setMode(.stdio)

        let resp = try await client.request(method: "GET", path: "/api/context/profile")
        XCTAssertEqual(resp.status, 200)
        let text = String(decoding: resp.body, as: UTF8.self)
        XCTAssertTrue(text.contains("SyMoNeuRaL"))
        #endif
    }

    func testRichReasoningSSEAndCustomerModelsDecoding() throws {
        XCTAssertEqual(
            SSEDeltaParser.parseRichLine("data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"Step 1\"}}]}"),
            .reasoning("Step 1")
        )
        XCTAssertEqual(
            SSEDeltaParser.parseRichLine("data: {\"choices\":[{\"delta\":{\"content\":\"Answer\"}}]}"),
            .content("Answer")
        )
        let usageLine = "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":10,\"completion_tokens\":20,\"total_tokens\":30,\"tok_per_sec\":49.2,\"billed_tokens\":45,\"reasoning_multiplier\":1.5,\"remaining_tokens\":24955}}"
        if case .usage(let u) = SSEDeltaParser.parseRichLine(usageLine) {
            XCTAssertEqual(u.billedTokens, 45)
            XCTAssertEqual(u.reasoningMultiplier, 1.5)
        } else {
            XCTFail("Expected usage event")
        }

        let feedbackJson = """
        {
          "ok": true,
          "zero_tokens": true,
          "feedback": {
            "id": 7,
            "ticket_ref": "SUG-0007",
            "category": "feature_request",
            "title": "Add dark charcoal macOS widget",
            "description": "Quick desktop prompt entry.",
            "status": "new",
            "user_email": "customer@example.com",
            "admin_note": "",
            "source": "ios_suggest",
            "conversation_consent": false,
            "created_utc": "2026-12-12T12:00:00Z"
          }
        }
        """.data(using: .utf8)!
        let fb = try JSONDecoder().decode(FeedbackSubmitResponse.self, from: feedbackJson)
        XCTAssertEqual(fb.feedback.ticketRef, "SUG-0007")
        XCTAssertEqual(fb.zeroTokens, true)

        let balJson = """
        {
          "ok": true,
          "balance_tokens": 25000,
          "lifetime_purchased": 350000,
          "lifetime_spent": 1200,
          "ledger": [{"id": 1, "delta_tokens": -25, "balance_after": 25000, "kind": "image_usage", "created_utc": "2026-12-12T12:00:00Z"}]
        }
        """.data(using: .utf8)!
        let bal = try JSONDecoder().decode(BillingBalanceResponse.self, from: balJson)
        XCTAssertEqual(bal.balanceTokens, 25000)
        XCTAssertEqual(bal.ledger?.first?.deltaTokens, -25)

        let req = ChatCompletionRequest(
            model: "symon",
            messages: [ChatCompletionMessage(role: .user, content: "hi")],
            stream: true,
            reasoning: true,
            reasoningEffort: "ultra",
            openMcpEnabled: true,
            privacyMode: "anonymous",
            studioMode: "sigil"
        )
        let reqObj = try XCTUnwrap(JSONSerialization.jsonObject(with: try JSONEncoder().encode(req)) as? [String: Any])
        XCTAssertEqual(reqObj["reasoning_effort"] as? String, "ultra")
        XCTAssertEqual(reqObj["privacy_mode"] as? String, "anonymous")
        XCTAssertEqual(reqObj["studio_mode"] as? String, "sigil")
    }

    func testMakeURLRequestAndNormalizedPathPreserveQueryStrings() {
        let client = SymonAPIClient(baseURL: SymonEndpoints.publicPortalBaseURL, bearerToken: "tok_q")
        let attReq = client.makeURLRequest(path: "api/admin/ide/attachments?limit=20")
        XCTAssertEqual(attReq.url?.absoluteString, "https://symoneural.com/api/admin/ide/attachments?limit=20")
        XCTAssertFalse(attReq.url?.absoluteString.contains("%3F") ?? true)

        let fbURL = SymonEndpoints.normalizedPathURL(
            host: "symoneural.com",
            path: "/api/admin/feedback?limit=50&status=new"
        )
        XCTAssertEqual(fbURL?.absoluteString, "https://symoneural.com/api/admin/feedback?limit=50&status=new")
    }

    func testAdminAndCustomerClientRequestsOverMockSession() async throws {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockSymonURLProtocol.self]
        let mockSession = URLSession(configuration: cfg)
        let client = SymonAPIClient(
            baseURL: SymonEndpoints.publicPortalBaseURL,
            bearerToken: "tok_mock",
            session: mockSession
        )

        MockSymonURLProtocol.handler = { req in
            let full = req.url?.absoluteString ?? ""
            XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer tok_mock")
            if full == "https://symoneural.com/api/admin/ide/attachments?limit=15" {
                return (200, Data(#"{"ok":true,"attachments":[]}"#.utf8))
            }
            if full == "https://symoneural.com/api/admin/feedback?limit=25&status=new" {
                return (200, Data(#"{"ok":true,"items":[]}"#.utf8))
            }
            if full == "https://symoneural.com/api/billing/balance" {
                return (200, Data(#"{"ok":true,"balance_tokens":1200,"lifetime_purchased":5000,"lifetime_spent":3800,"ledger":[]}"#.utf8))
            }
            if full == "https://symoneural.com/api/chat/open-mcp/catalog" {
                return (200, Data(#"{"ok":true,"servers":[{"id":"weather","name":"SymonWeather","transport":"stdio","enabled":true,"auth_required":false}]}"#.utf8))
            }
            if full == "https://symoneural.com/v1/models" {
                return (200, Data(#"{"object":"list","data":[{"id":"symon","object":"model","owned_by":"SymonSaysLLC"}]}"#.utf8))
            }
            return (404, Data("unexpected url: \(full)".utf8))
        }
        defer { MockSymonURLProtocol.handler = nil }

        let atts = try await client.fetchIdeAttachments(limit: 15)
        XCTAssertTrue(atts.ok)
        let fb = try await client.fetchAdminFeedback(status: "new", limit: 25)
        XCTAssertTrue(fb.ok)
        let bal = try await client.fetchBillingBalance()
        XCTAssertEqual(bal.balanceTokens, 1200)
        let mcp = try await client.fetchOpenMcpCatalog()
        XCTAssertEqual(mcp.resolvedServers.first?.displayName, "SymonWeather")
        let models = try await client.listModels()
        XCTAssertEqual(models.first?.id, "symon")
    }

    func testSharedChatURLParserOnlyAcceptsValidShareLinks() {
        let validId = "AbCdEf0123456789_-XyZw"
        XCTAssertEqual(
            SharedChatURLParser.extractShareId(from: URL(string: "https://symoneural.com/share/\(validId)/")!),
            validId
        )
        XCTAssertEqual(
            SharedChatURLParser.extractShareId(from: URL(string: "https://symoneural.com/share/\(validId)")!),
            validId
        )
        XCTAssertEqual(
            SharedChatURLParser.extractShareId(
                from: URL(string: "http://127.0.0.1:8000/share/\(validId)/")!,
                additionalHost: "127.0.0.1:8000"
            ),
            validId
        )
        // Must reject non-/share/* paths, invalid IDs, extra segments, and unknown hosts
        XCTAssertNil(SharedChatURLParser.extractShareId(from: URL(string: "https://symoneural.com/symonchat/")!))
        XCTAssertNil(SharedChatURLParser.extractShareId(from: URL(string: "https://symoneural.com/share/too-short")!))
        XCTAssertNil(SharedChatURLParser.extractShareId(from: URL(string: "https://symoneural.com/share/\(validId)/extra")!))
        XCTAssertNil(SharedChatURLParser.extractShareId(from: URL(string: "https://evil.example/share/\(validId)/")!))
        XCTAssertNil(SharedChatURLParser.extractShareId(from: URL(string: "javascript:alert(1)")!))
    }

    func testFetchPublicSharedChatOmitsAuthorizationAndDecodesSnapshot() async throws {
        let validId = "AbCdEf0123456789_-XyZw"
        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockSymonURLProtocol.self]
        let mockSession = URLSession(configuration: cfg)
        let client = SymonAPIClient(
            baseURL: SymonEndpoints.publicPortalBaseURL,
            bearerToken: "tok_should_not_leak",
            session: mockSession
        )

        MockSymonURLProtocol.handler = { req in
            XCTAssertNil(req.value(forHTTPHeaderField: "Authorization"))
            XCTAssertFalse(req.httpShouldHandleCookies)
            let full = req.url?.absoluteString ?? ""
            if full == "https://symoneural.com/api/public/chat-shares/\(validId)" {
                let json = """
                {
                  "id": "\(validId)",
                  "title": "Tank problem",
                  "created_at": 1765800000,
                  "updated_at": 1765800060,
                  "messages": [
                    {"role": "user", "content": "Integrate x^2 sin(x)", "attachment_note": "1 attachment omitted"},
                    {
                      "role": "assistant",
                      "content": "Here it is.",
                      "meta": "412 tok · 48 tok/s",
                      "appCards": [{"app_id": "ravencalc", "kind": "compute", "title": "RavenCalc · Integrate", "result": {"text": "-x**2*cos(x)", "latex": "-x^2\\\\cos x"}}],
                      "toolExecutions": [{"connector_label": "RavenCalc", "tool_name": "ravencalc_compute", "status": "ok", "connector_state": "", "read_only": true, "latency_ms": 88.4}]
                    }
                  ]
                }
                """
                return (200, Data(json.utf8))
            }
            return (404, Data(#"{"detail":"not found"}"#.utf8))
        }
        defer { MockSymonURLProtocol.handler = nil }

        let doc = try await client.fetchPublicSharedChat(id: validId)
        XCTAssertEqual(doc.id, validId)
        XCTAssertEqual(doc.title, "Tank problem")
        XCTAssertEqual(doc.messages.count, 2)
        XCTAssertEqual(doc.messages[0].attachmentNote, "1 attachment omitted")
        XCTAssertEqual(doc.messages[1].appCards?.first?.result?.text, "-x**2*cos(x)")
        XCTAssertEqual(doc.messages[1].toolExecutions?.first?.toolName, "ravencalc_compute")

        do {
            _ = try await client.fetchPublicSharedChat(id: "bad-id")
            XCTFail("Expected invalidEndpoint for malformed share ID")
        } catch SymonClientError.invalidEndpoint {
            // expected
        }
    }

    func testGitHubOAuthStatusDecodingAndStartURLBuilder() async throws {
        let sample = """
        {
          "authorized": false,
          "authenticated": false,
          "oauth_providers": {
            "github": {
              "enabled": true,
              "label": "GitHub",
              "start_url": "/api/auth/github/start",
              "callback_path": "/api/auth/github/callback"
            }
          }
        }
        """.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(AuthStatusResponse.self, from: sample)
        XCTAssertEqual(decoded.oauthProviders?["github"]?.enabled, true)
        XCTAssertEqual(decoded.oauthProviders?["github"]?.startUrl, "/api/auth/github/start")
        XCTAssertEqual(decoded.oauthProviders?["github"]?.callbackPath, "/api/auth/github/callback")

        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockSymonURLProtocol.self]
        let mockSession = URLSession(configuration: cfg)
        let client = SymonAPIClient(baseURL: SymonEndpoints.publicPortalBaseURL, session: mockSession)
        let startURL = try XCTUnwrap(client.githubOAuthStartURL(mobileRedirect: "symoncontrol://oauth/callback"))
        let comps = try XCTUnwrap(URLComponents(url: startURL, resolvingAgainstBaseURL: false))
        XCTAssertEqual(comps.path, "/api/auth/github/start")
        let items = Dictionary(uniqueKeysWithValues: (comps.queryItems ?? []).map { ($0.name, $0.value ?? "") })
        XCTAssertEqual(items["mobile_redirect"], "symoncontrol://oauth/callback")
        XCTAssertEqual(items["next"], "/administration/")

        let googleStartURL = try XCTUnwrap(client.googleOAuthStartURL(mobileRedirect: "symoncontrol://oauth/callback"))
        let gComps = try XCTUnwrap(URLComponents(url: googleStartURL, resolvingAgainstBaseURL: false))
        XCTAssertEqual(gComps.path, "/api/auth/google/start")
        let gItems = Dictionary(uniqueKeysWithValues: (gComps.queryItems ?? []).map { ($0.name, $0.value ?? "") })
        XCTAssertEqual(gItems["mobile_redirect"], "symoncontrol://oauth/callback")
        XCTAssertEqual(gItems["next"], "/administration/")

        MockSymonURLProtocol.handler = { req in
            XCTAssertEqual(req.httpMethod, "POST")
            XCTAssertEqual(req.url?.path, "/api/auth/oauth/exchange")
            let json = #"{"ok":true,"user":{"id":1,"email":"gmcdonald@symoneural.com","role":"owner","active":true},"redirect":"/administration/"}"#
            return (200, Data(json.utf8))
        }
        defer { MockSymonURLProtocol.handler = nil }

        let exchanged = try await client.exchangeOAuthCode("code_single_use_test_123456")
        XCTAssertTrue(exchanged.ok)
        XCTAssertEqual(exchanged.user?.email, "gmcdonald@symoneural.com")
        XCTAssertEqual(exchanged.user?.role, "owner")
    }
}
