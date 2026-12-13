// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public enum SymonTransportMode: String, Sendable, CaseIterable, Codable {
    case stdio
    case http
}

public struct SymonRawResponse: Sendable {
    public let status: Int
    public let body: Data
    public let elapsedMs: Double

    public init(status: Int, body: Data, elapsedMs: Double) {
        self.status = status
        self.body = body
        self.elapsedMs = elapsedMs
    }
}

public func symonDefaultLocalTransport() -> SymonTransportMode {
    if let env = ProcessInfo.processInfo.environment["SYMON_LOCAL_TRANSPORT"]?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
       let mode = SymonTransportMode(rawValue: env) {
        return mode
    }
    return .stdio
}

#if os(macOS) || os(Linux)
public final class SymonLocalStdioBridge: @unchecked Sendable {
    private let lock = NSLock()
    private let stackRoot: URL
    private var process: Process?
    private var stdinHandle: FileHandle?
    private var stdoutHandle: FileHandle?
    private var readBuffer = Data()
    private var seq: UInt64 = 0

    public init(stackRoot: URL? = nil) {
        if let explicit = stackRoot {
            self.stackRoot = explicit
        } else if let envRoot = ProcessInfo.processInfo.environment["SYMON_STACK_ROOT"], !envRoot.isEmpty {
            self.stackRoot = URL(fileURLWithPath: envRoot)
        } else {
            self.stackRoot = URL(fileURLWithPath: "/home/google/SymonStack")
        }
    }

    deinit {
        close()
    }

    private static func resolvePythonExecutable(stackRoot: URL) -> String {
        if let envPy = ProcessInfo.processInfo.environment["SYMON_PYTHON"]?.trimmingCharacters(in: .whitespacesAndNewlines),
           !envPy.isEmpty,
           FileManager.default.isExecutableFile(atPath: envPy) {
            return envPy
        }
        var cursor = stackRoot
        for _ in 0..<6 {
            let candidate = cursor.appendingPathComponent(".venv/bin/python").path
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
            let parent = cursor.deletingLastPathComponent()
            if parent.path == cursor.path {
                break
            }
            cursor = parent
        }
        let defaultVenv = "/home/google/SymonStack/.venv/bin/python"
        if FileManager.default.isExecutableFile(atPath: defaultVenv) {
            return defaultVenv
        }
        return "/usr/bin/python3"
    }

    private func ensureStartedLocked() throws {
        if let p = process, p.isRunning {
            return
        }
        closeLocked()

        let pyPath = Self.resolvePythonExecutable(stackRoot: stackRoot)
        let scriptPath = stackRoot.appendingPathComponent("engine/api/stdio_server.py").path

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pyPath)
        proc.arguments = ["-u", scriptPath]
        proc.currentDirectoryURL = stackRoot.appendingPathComponent("engine/api")
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        env["SYMON_LOCAL_TRANSPORT"] = "stdio"
        proc.environment = env

        let inPipe = Pipe()
        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardInput = inPipe
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        try proc.run()
        self.process = proc
        self.stdinHandle = inPipe.fileHandleForWriting
        self.stdoutHandle = outPipe.fileHandleForReading

        // Drain initial "ready" line cleanly.
        while true {
            guard let line = readLineLocked() else {
                throw SymonClientError.transportError("engine/api stdio exited before emitting ready frame")
            }
            if line.contains("\"ready\"") {
                break
            }
        }
    }

    private func readLineLocked() -> String? {
        guard let handle = stdoutHandle else { return nil }
        while true {
            if let nlIndex = readBuffer.firstIndex(of: 0x0A) {
                let lineData = readBuffer.subdata(in: readBuffer.startIndex..<nlIndex)
                readBuffer.removeSubrange(readBuffer.startIndex...nlIndex)
                return String(decoding: lineData, as: UTF8.self)
            }
            let chunk = handle.availableData
            if chunk.isEmpty {
                if readBuffer.isEmpty { return nil }
                let tail = String(decoding: readBuffer, as: UTF8.self)
                readBuffer.removeAll(keepingCapacity: true)
                return tail
            }
            readBuffer.append(chunk)
        }
    }

    public func request(
        method: String = "GET",
        path: String,
        headers: [[String]] = [["Accept", "application/json"]],
        body: Data? = nil
    ) throws -> SymonRawResponse {
        let start = DispatchTime.now().uptimeNanoseconds
        lock.lock()
        defer { lock.unlock() }

        try ensureStartedLocked()
        seq += 1
        let reqId = "swift_\(seq)"

        let parts = path.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)
        let cleanPath = String(parts[0])
        let query = parts.count > 1 ? String(parts[1]) : ""

        let envelope: [String: Any] = [
            "id": reqId,
            "method": method.uppercased(),
            "path": cleanPath,
            "raw_path": cleanPath,
            "query_string": query,
            "headers": headers,
            "body_b64": body?.base64EncodedString() ?? "",
            "client": ["127.0.0.1", 0],
        ]
        var lineData = try JSONSerialization.data(withJSONObject: envelope, options: [])
        lineData.append(0x0A)
        guard let sin = stdinHandle else {
            throw SymonClientError.transportError("stdio stdin closed")
        }
        try sin.write(contentsOf: lineData)

        var status = 500
        var outBody = Data()
        while true {
            guard let rawLine = readLineLocked() else {
                throw SymonClientError.transportError("stdio EOF waiting for end frame")
            }
            guard let rawData = rawLine.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: rawData) as? [String: Any],
                  (obj["id"] as? String) == reqId else {
                continue
            }
            let ev = obj["event"] as? String ?? ""
            if ev == "start" {
                status = obj["status"] as? Int ?? 500
            } else if ev == "chunk", let b64 = obj["data_b64"] as? String, !b64.isEmpty {
                if let decoded = Data(base64Encoded: b64) {
                    outBody.append(decoded)
                }
            } else if ev == "end" {
                break
            }
        }
        let elapsedMs = Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000.0
        return SymonRawResponse(status: status, body: outBody, elapsedMs: elapsedMs)
    }

    private func closeLocked() {
        try? stdinHandle?.close()
        stdinHandle = nil
        stdoutHandle = nil
        readBuffer.removeAll(keepingCapacity: false)
        if let p = process, p.isRunning {
            p.terminate()
            p.waitUntilExit()
        }
        process = nil
    }

    public func close() {
        lock.lock()
        defer { lock.unlock() }
        closeLocked()
    }
}

public final class SymonDualTransportClient: @unchecked Sendable {
    private let lock = NSLock()
    private var _mode: SymonTransportMode
    public let httpClient: SymonAPIClient
    public let stdioBridge: SymonLocalStdioBridge

    public init(
        mode: SymonTransportMode = symonDefaultLocalTransport(),
        httpBaseURL: URL = SymonEndpoints.publicPortalBaseURL,
        bearerToken: String? = nil,
        stackRoot: URL? = nil
    ) {
        self._mode = mode
        self.httpClient = SymonAPIClient(baseURL: httpBaseURL, bearerToken: bearerToken)
        self.stdioBridge = SymonLocalStdioBridge(stackRoot: stackRoot)
    }

    public var mode: SymonTransportMode {
        lock.lock()
        defer { lock.unlock() }
        return _mode
    }

    public func setMode(_ next: SymonTransportMode) {
        lock.lock()
        defer { lock.unlock() }
        _mode = next
    }

    public func request(method: String = "GET", path: String, body: Data? = nil) async throws -> SymonRawResponse {
        if mode == .stdio {
            var hdrs = [["Accept", "application/json"]]
            if body != nil { hdrs.append(["Content-Type", "application/json"]) }
            if let tok = httpClient.bearerToken, !tok.isEmpty {
                hdrs.append(["Authorization", "Bearer \(tok)"])
            }
            return try stdioBridge.request(method: method, path: path, headers: hdrs, body: body)
        }
        let start = DispatchTime.now().uptimeNanoseconds
        let req = httpClient.makeURLRequest(path: path, method: method, body: body)
        let (data, resp) = try await URLSession.shared.data(for: req)
        let status = (resp as? HTTPURLResponse)?.statusCode ?? 500
        let elapsedMs = Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000.0
        return SymonRawResponse(status: status, body: data, elapsedMs: elapsedMs)
    }

    public func close() {
        stdioBridge.close()
    }
}
#endif
