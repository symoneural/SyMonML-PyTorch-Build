import Foundation

enum RestreamError: Error, CustomStringConvertible {
    case ffmpegNotFound
    case invalidChannelID
    case processFailed(Int32)

    var description: String {
        switch self {
        case .ffmpegNotFound: return "ffmpeg not found on PATH"
        case .invalidChannelID: return "invalid channel ID"
        case .processFailed(let code): return "ffmpeg exited with code \(code)"
        }
    }
}

/// Manages long-running ffmpeg processes that generate HLS playlists/segments.
/// OS-agnostic: requires only an `ffmpeg` binary on PATH.
actor RestreamManager {
    private struct Running {
        let process: Process
        let startedAt: Date
        let inputURL: URL
        let outputDir: URL
    }

    private let hlsRoot: URL
    private var running: [String: Running] = [:]

    init(hlsRoot: URL) {
        self.hlsRoot = hlsRoot.standardizedFileURL
    }

    /// Resolves `ffmpeg` executable from PATH so `Process.executableURL` works reliably.
    nonisolated static func resolveFFmpegURL() -> URL? {
        let pathEnv = ProcessInfo.processInfo.environment["PATH"] ?? "/usr/local/bin:/usr/bin:/bin"
        for dir in pathEnv.split(separator: ":") {
            let candidate = URL(fileURLWithPath: String(dir), isDirectory: true)
                .appendingPathComponent("ffmpeg")
            if FileManager.default.isExecutableFile(atPath: candidate.path) {
                return candidate
            }
        }
        return nil
    }

    nonisolated func verifyFFmpegAvailable() throws {
        guard let ffmpegURL = Self.resolveFFmpegURL() else {
            throw RestreamError.ffmpegNotFound
        }
        let p = Process()
        p.executableURL = ffmpegURL
        p.arguments = ["-version"]
        p.standardOutput = Pipe()
        p.standardError = Pipe()
        do {
            try p.run()
            p.waitUntilExit()
            if p.terminationStatus != 0 { throw RestreamError.ffmpegNotFound }
        } catch {
            throw RestreamError.ffmpegNotFound
        }
    }

    func ensureRestream(channelID: String, inputURL: URL) async throws {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "_-"))
        guard !channelID.isEmpty,
              channelID.unicodeScalars.allSatisfy({ allowed.contains($0) }) else {
            throw RestreamError.invalidChannelID
        }

        if let existing = running[channelID], existing.process.isRunning {
            return
        }

        guard let ffmpegURL = Self.resolveFFmpegURL() else {
            throw RestreamError.ffmpegNotFound
        }

        let outDir = hlsRoot.appendingPathComponent(channelID, isDirectory: true)
        try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

        // Clear old files
        if let items = try? FileManager.default.contentsOfDirectory(at: outDir, includingPropertiesForKeys: nil) {
            for u in items where (u.lastPathComponent.hasSuffix(".ts") || u.lastPathComponent.hasSuffix(".m3u8")) {
                try? FileManager.default.removeItem(at: u)
            }
        }

        let playlist = outDir.appendingPathComponent("index.m3u8").path
        let segPattern = outDir.appendingPathComponent("seg_%05d.ts").path

        // Fast path: copy video if already H.264; encode audio to AAC for browsers.
        // If a source is incompatible, change -c:v copy -> libx264 and add presets.
        let args: [String] = [
            "-hide_banner",
            "-loglevel", "warning",
            "-fflags", "+genpts",
            "-i", inputURL.absoluteString,

            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",

            "-f", "hls",
            "-hls_time", "2",
            "-hls_list_size", "6",
            "-hls_flags", "delete_segments+append_list+program_date_time",
            "-hls_segment_filename", segPattern,
            playlist
        ]

        let proc = Process()
        proc.executableURL = ffmpegURL
        proc.arguments = args

        let errPipe = Pipe()
        proc.standardError = errPipe
        proc.standardOutput = Pipe()

        do {
            try proc.run()
        } catch {
            throw RestreamError.ffmpegNotFound
        }

        running[channelID] = Running(process: proc, startedAt: Date(), inputURL: inputURL, outputDir: outDir)

        // Drain stderr asynchronously to avoid pipe backpressure
        Task.detached {
            let fh = errPipe.fileHandleForReading
            while true {
                let data = fh.availableData
                if data.isEmpty { break }
                if let s = String(data: data, encoding: .utf8) {
                    let line = s.trimmingCharacters(in: .whitespacesAndNewlines)
                    if !line.isEmpty {
                        print("[ffmpeg:\(channelID)] \(line)")
                    }
                }
            }
        }
    }

    func stop(channelID: String) {
        if let r = running[channelID] {
            r.process.terminate()
        }
        running.removeValue(forKey: channelID)
    }

    func list() -> [String] {
        running.keys.sorted()
    }
}
