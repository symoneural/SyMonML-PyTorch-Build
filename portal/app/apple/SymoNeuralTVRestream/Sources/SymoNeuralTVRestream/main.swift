import Foundation
import Hummingbird
import HummingbirdFoundation

// MARK: - Config
struct AppConfig {
    var host: String = ProcessInfo.processInfo.environment["SYM_HOST"] ?? "0.0.0.0"
    var port: Int = Int(ProcessInfo.processInfo.environment["SYM_PORT"] ?? "8080") ?? 8080

    /// Template for BWUP-style sources. Use "{id}" placeholder.
    /// Example: https://bwup.xyz/live/{id}.ts
    var bwupTemplate: String = ProcessInfo.processInfo.environment["SYM_BWUP_TEMPLATE"] ?? "https://bwup.xyz/live/{id}.ts"

    /// Where HLS playlists/segments are written. Served at /hls/...
    var hlsRoot: URL = {
        let p = ProcessInfo.processInfo.environment["SYM_HLS_ROOT"] ?? "./data/hls"
        return URL(fileURLWithPath: p, isDirectory: true)
    }()
}

struct JSONMessage: Codable {
    let ok: Bool
    let message: String
}

struct HlsStartResponse: Codable {
    let ok: Bool
    let streamID: String
    let inputURL: String
    let playlistURL: String
}

// MARK: - Helpers
func getQueryValue(_ req: Request, key: String) -> String? {
    // Very small query parser (avoids extra dependencies).
    guard let q = req.uri.query, !q.isEmpty else { return nil }
    for part in q.split(separator: "&") {
        let kv = part.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
        guard kv.count >= 1 else { continue }
        let k = String(kv[0])
        let v = kv.count == 2 ? String(kv[1]) : ""
        if k == key {
            return v.removingPercentEncoding ?? v
        }
    }
    return nil
}

// MARK: - Boot
let config = AppConfig()
let fileIO = FileIO(threadPool: .singleton)

// Restream manager owns ffmpeg processes.
let restream = RestreamManager(fileIO: fileIO, hlsRoot: config.hlsRoot)

var router = Router()

// Global middleware
router.add(middleware: CORSMiddleware()) // allow all by default
router.add(middleware: LogRequestsMiddleware())

// Frontend
router.get("") { _, _ in
    let buffer = try await fileIO.loadFile(path: "Public/index.html")
    var res = Response(status: .ok, body: .init(byteBuffer: buffer))
    res.headers.replaceOrAdd(name: "content-type", value: "text/html; charset=utf-8")
    res.headers.replaceOrAdd(name: "cache-control", value: "no-cache")
    return res
}
router.get("player.js") { _, _ in
    let buffer = try await fileIO.loadFile(path: "Public/player.js")
    var res = Response(status: .ok, body: .init(byteBuffer: buffer))
    res.headers.replaceOrAdd(name: "content-type", value: "application/javascript; charset=utf-8")
    res.headers.replaceOrAdd(name: "cache-control", value: "no-cache")
    return res
}
router.get("styles.css") { _, _ in
    let buffer = try await fileIO.loadFile(path: "Public/styles.css")
    var res = Response(status: .ok, body: .init(byteBuffer: buffer))
    res.headers.replaceOrAdd(name: "content-type", value: "text/css; charset=utf-8")
    res.headers.replaceOrAdd(name: "cache-control", value: "no-cache")
    return res
}

// Health
router.get("health") { _, _ in
    let msg = JSONMessage(ok: true, message: "ok")
    var res = Response(status: .ok, body: .init(data: try JSONEncoder().encode(msg)))
    res.headers.replaceOrAdd(name: "content-type", value: "application/json")
    return res
}

// Start BWUP live restream -> returns /hls/<channel>/index.m3u8
router.get("tv", "live", "hls", ":id") { req, _ in
    guard let id = req.parameters.get("id"), !id.isEmpty else {
        let payload = JSONMessage(ok: false, message: "missing id")
        return Response(status: .badRequest, body: .init(data: try JSONEncoder().encode(payload)))
    }

    // Allow overriding the template per-request, useful for testing other sources:
    // /tv/live/hls/12?tmpl=https%3A%2F%2Fexample.com%2Flive%2F%7Bid%7D.ts
    let tmpl = getQueryValue(req, key: "tmpl") ?? config.bwupTemplate

    let input = tmpl.replacingOccurrences(of: "{id}", with: id)
    guard let inputURL = URL(string: input) else {
        let payload = JSONMessage(ok: false, message: "invalid input url")
        return Response(status: .badRequest, body: .init(data: try JSONEncoder().encode(payload)))
    }

    let channelID = "bwup_live_\(id)"
    let playlistPath = "/hls/\(channelID)/index.m3u8"

    do {
        try await restream.ensureRestream(channelID: channelID, inputURL: inputURL)
        let payload = HlsStartResponse(ok: true, streamID: id, inputURL: input, playlistURL: playlistPath)
        var res = Response(status: .ok, body: .init(data: try JSONEncoder().encode(payload)))
        res.headers.replaceOrAdd(name: "content-type", value: "application/json")
        res.headers.replaceOrAdd(name: "cache-control", value: "no-store")
        return res
    } catch {
        let payload = JSONMessage(ok: false, message: "Failed to start restream: \(error)")
        var res = Response(status: .internalServerError, body: .init(data: try JSONEncoder().encode(payload)))
        res.headers.replaceOrAdd(name: "content-type", value: "application/json")
        res.headers.replaceOrAdd(name: "cache-control", value: "no-store")
        return res
    }
}

// Serve HLS files (playlist + segments)
router.get("hls", "**") { req, _ in
    let rel = req.parameters.getCatchAll().joined(separator: "/")
    let safeRel = rel.replacingOccurrences(of: "..", with: "")
    let onDisk = config.hlsRoot.appendingPathComponent(safeRel).path

    do {
        let buffer = try await fileIO.loadFile(path: onDisk)
        var res = Response(status: .ok, body: .init(byteBuffer: buffer))

        if onDisk.hasSuffix(".m3u8") {
            res.headers.replaceOrAdd(name: "content-type", value: "application/vnd.apple.mpegurl")
        } else if onDisk.hasSuffix(".ts") {
            res.headers.replaceOrAdd(name: "content-type", value: "video/mp2t")
        } else {
            res.headers.replaceOrAdd(name: "content-type", value: "application/octet-stream")
        }

        res.headers.replaceOrAdd(name: "cache-control", value: "no-cache")
        res.headers.replaceOrAdd(name: "access-control-allow-origin", value: "*")
        return res
    } catch {
        return Response(status: .notFound, body: .init(string: "not found"))
    }
}

// MARK: - App start
let app = Application(
    router: router,
    configuration: .init(address: .hostname(config.host, port: config.port))
)

print("SymoNeuralTVRestream listening on http://\(config.host):\(config.port)")
print("BWUP template: \(config.bwupTemplate)")
print("HLS root: \(config.hlsRoot.path)")

// Try to detect ffmpeg early
do {
    try restream.verifyFFmpegAvailable()
    print("ffmpeg: OK")
} catch {
    print("ffmpeg: NOT AVAILABLE (\(error)). Live restream endpoints will fail until ffmpeg is installed and on PATH.")
}

try await app.runService()
