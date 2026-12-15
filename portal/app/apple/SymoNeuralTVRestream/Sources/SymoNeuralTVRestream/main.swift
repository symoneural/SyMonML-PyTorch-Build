import Foundation
import Hummingbird

// MARK: - Config
struct AppConfig: Sendable {
    var host: String = ProcessInfo.processInfo.environment["SYM_HOST"] ?? "0.0.0.0"
    var port: Int = Int(ProcessInfo.processInfo.environment["SYM_PORT"] ?? "8080") ?? 8080

    /// Template for BWUP-style sources. Use "{id}" placeholder.
    /// Example: https://bwup.xyz/live/{id}.ts
    var bwupTemplate: String = ProcessInfo.processInfo.environment["SYM_BWUP_TEMPLATE"] ?? "https://bwup.xyz/live/{id}.ts"

    /// Where HLS playlists/segments are written. Served at /hls/...
    var hlsRoot: URL = {
        let p = ProcessInfo.processInfo.environment["SYM_HLS_ROOT"] ?? "./data/hls"
        return URL(fileURLWithPath: p, isDirectory: true).standardizedFileURL
    }()

    /// Where Public web assets live.
    var publicRoot: String = ProcessInfo.processInfo.environment["SYM_PUBLIC_ROOT"] ?? "Public"
}

struct JSONMessage: Codable, Sendable {
    let ok: Bool
    let message: String
}

struct HlsStartResponse: Codable, Sendable {
    let ok: Bool
    let streamID: String
    let inputURL: String
    let playlistURL: String
}

// MARK: - Helpers
func jsonResponse<T: Encodable>(_ value: T, status: HTTPResponse.Status = .ok, noStore: Bool = false) throws -> Response {
    let data = try JSONEncoder().encode(value)
    var headers = HTTPFields()
    headers[.contentType] = "application/json; charset=utf-8"
    if noStore {
        headers[.cacheControl] = "no-store"
    }
    return Response(status: status, headers: headers, body: .init(byteBuffer: ByteBuffer(bytes: data)))
}

func safeHlsFilePath(hlsRoot: URL, components: [Substring]) -> String? {
    guard !components.isEmpty else { return nil }
    var target = hlsRoot.standardizedFileURL
    for rawPart in components {
        let part = String(rawPart)
        if part.isEmpty || part == "." || part == ".." || part.contains("/") || part.contains("\\") {
            return nil
        }
        target.appendPathComponent(part)
    }
    let resolved = target.standardizedFileURL.path
    let rootPrefix = hlsRoot.standardizedFileURL.path.hasSuffix("/")
        ? hlsRoot.standardizedFileURL.path
        : hlsRoot.standardizedFileURL.path + "/"
    guard resolved.hasPrefix(rootPrefix) else { return nil }
    return resolved
}

// MARK: - Boot
let config = AppConfig()
let fileIO = FileIO(threadPool: .singleton)

// Restream manager owns ffmpeg processes.
let restream = RestreamManager(hlsRoot: config.hlsRoot)

let router = Router()

// Global middleware
router.middlewares.add(CORSMiddleware(allowOrigin: .all))
router.middlewares.add(LogRequestsMiddleware())

// Frontend
router.get("") { _, context in
    let body = try await fileIO.loadFile(path: "\(config.publicRoot)/index.html", context: context)
    var headers = HTTPFields()
    headers[.contentType] = "text/html; charset=utf-8"
    headers[.cacheControl] = "no-cache"
    return Response(status: .ok, headers: headers, body: body)
}
router.get("player.js") { _, context in
    let body = try await fileIO.loadFile(path: "\(config.publicRoot)/player.js", context: context)
    var headers = HTTPFields()
    headers[.contentType] = "application/javascript; charset=utf-8"
    headers[.cacheControl] = "no-cache"
    return Response(status: .ok, headers: headers, body: body)
}
router.get("styles.css") { _, context in
    let body = try await fileIO.loadFile(path: "\(config.publicRoot)/styles.css", context: context)
    var headers = HTTPFields()
    headers[.contentType] = "text/css; charset=utf-8"
    headers[.cacheControl] = "no-cache"
    return Response(status: .ok, headers: headers, body: body)
}

// Health
router.get("health") { _, _ in
    try jsonResponse(JSONMessage(ok: true, message: "ok"))
}

// Start BWUP live restream -> returns /hls/<channel>/index.m3u8
router.get("tv/live/hls/:id") { req, context in
    guard let id = context.parameters.get("id"), !id.isEmpty else {
        return try jsonResponse(JSONMessage(ok: false, message: "missing id"), status: .badRequest, noStore: true)
    }

    let allowedID = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "_-"))
    guard id.unicodeScalars.allSatisfy({ allowedID.contains($0) }) else {
        return try jsonResponse(JSONMessage(ok: false, message: "invalid id"), status: .badRequest, noStore: true)
    }

    // Allow overriding the template per-request, useful for testing other sources:
    // /tv/live/hls/12?tmpl=https%3A%2F%2Fexample.com%2Flive%2F%7Bid%7D.ts
    let tmpl = req.uri.queryParameters.get("tmpl") ?? config.bwupTemplate

    let input = tmpl.replacingOccurrences(of: "{id}", with: id)
    guard let inputURL = URL(string: input),
          let scheme = inputURL.scheme?.lowercased(),
          scheme == "http" || scheme == "https" else {
        return try jsonResponse(JSONMessage(ok: false, message: "invalid input url"), status: .badRequest, noStore: true)
    }

    let channelID = "bwup_live_\(id)"
    let playlistPath = "/hls/\(channelID)/index.m3u8"

    do {
        try await restream.ensureRestream(channelID: channelID, inputURL: inputURL)
        return try jsonResponse(
            HlsStartResponse(ok: true, streamID: id, inputURL: input, playlistURL: playlistPath),
            status: .ok,
            noStore: true
        )
    } catch {
        return try jsonResponse(
            JSONMessage(ok: false, message: "Failed to start restream: \(error)"),
            status: .internalServerError,
            noStore: true
        )
    }
}

// Serve HLS files (playlist + segments)
router.get("hls/**") { _, context in
    guard let onDisk = safeHlsFilePath(hlsRoot: config.hlsRoot, components: context.parameters.getCatchAll()) else {
        return Response(status: .badRequest, body: .init(byteBuffer: ByteBuffer(string: "invalid path")))
    }

    do {
        let body = try await fileIO.loadFile(path: onDisk, context: context)
        var headers = HTTPFields()

        if onDisk.hasSuffix(".m3u8") {
            headers[.contentType] = "application/vnd.apple.mpegurl"
        } else if onDisk.hasSuffix(".ts") {
            headers[.contentType] = "video/mp2t"
        } else {
            headers[.contentType] = "application/octet-stream"
        }

        headers[.cacheControl] = "no-cache"
        headers[.accessControlAllowOrigin] = "*"
        return Response(status: .ok, headers: headers, body: body)
    } catch {
        return Response(status: .notFound, body: .init(byteBuffer: ByteBuffer(string: "not found")))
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
