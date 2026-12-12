import Foundation
import SymonKit

@main
struct SymonSwiftCLI {
    static func main() async {
        let args = CommandLine.arguments
        var mode = symonDefaultLocalTransport()
        var host = "http://127.0.0.1:8000"
        var path = "/health"
        var bench = 0

        var i = 1
        while i < args.count {
            switch args[i] {
            case "--transport" where i + 1 < args.count:
                if let parsed = SymonTransportMode(rawValue: args[i + 1].lowercased()) {
                    mode = parsed
                }
                i += 2
            case "--host" where i + 1 < args.count:
                host = args[i + 1]
                i += 2
            case "--path" where i + 1 < args.count:
                path = args[i + 1]
                i += 2
            case "--bench" where i + 1 < args.count:
                bench = Int(args[i + 1]) ?? 20
                i += 2
            default:
                i += 1
            }
        }

        let token = ProcessInfo.processInfo.environment["SYMON_ADMIN_TOKEN"]
        guard let url = URL(string: host) else {
            FileHandle.standardError.write(Data("Invalid host URL\n".utf8))
            exit(2)
        }
        let client = SymonDualTransportClient(mode: mode, httpBaseURL: url, bearerToken: token)
        defer { client.close() }

        do {
            if bench > 0 {
                _ = try await client.request(method: "GET", path: path)
                var samples: [Double] = []
                samples.reserveCapacity(bench)
                var status = 0
                for _ in 0..<bench {
                    let r = try await client.request(method: "GET", path: path)
                    status = r.status
                    samples.append(r.elapsedMs)
                }
                samples.sort()
                let mean = samples.reduce(0, +) / Double(samples.count)
                let p50 = samples[samples.count / 2]
                let p95 = samples[min(samples.count - 1, (samples.count * 95) / 100)]
                print(String(
                    format: #"{"runtime":"swift","transport":"%@","path":"%@","status":%d,"iters":%d,"mean_ms":%.3f,"p50_ms":%.3f,"p95_ms":%.3f}"#,
                    client.mode.rawValue, path, status, bench, mean, p50, p95
                ))
            } else {
                let r = try await client.request(method: "GET", path: path)
                let bodyStr = String(decoding: r.body, as: UTF8.self)
                print(String(
                    format: #"{"runtime":"swift","transport":"%@","status":%d,"elapsed_ms":%.3f,"body":%@}"#,
                    client.mode.rawValue, r.status, r.elapsedMs, bodyStr
                ))
            }
        } catch {
            FileHandle.standardError.write(Data("Swift SDK error: \(error)\n".utf8))
            exit(1)
        }
    }
}
