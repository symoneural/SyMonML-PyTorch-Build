// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public enum NetworkScope: String, Codable, Sendable, Equatable {
    case loopback = "Loopback"
    case privateLAN = "Local LAN"
    case publicInternet = "Public"
    case invalid = "Invalid"
}

public enum ProbeHealthState: String, Codable, Sendable, Equatable {
    case healthy = "Healthy"
    case degraded = "Degraded"
    case down = "Down"
}

public enum EndpointProbeError: Error, LocalizedError, Equatable, Sendable {
    case invalidURL(String)
    case unsupportedScheme(String)

    public var errorDescription: String? {
        switch self {
        case .invalidURL(let raw):
            return "Invalid endpoint URL: \(raw)"
        case .unsupportedScheme(let scheme):
            return "Unsupported URL scheme '\(scheme)'; use http or https."
        }
    }
}

public struct EndpointTarget: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public var name: String
    public var urlString: String
    public var expectedStatus: Int
    public var timeoutSeconds: Double
    public var warningLatencyMs: Double
    public var tags: [String]
    public var isPinned: Bool

    public init(
        id: String = UUID().uuidString,
        name: String,
        urlString: String,
        expectedStatus: Int = 200,
        timeoutSeconds: Double = 5.0,
        warningLatencyMs: Double = 250.0,
        tags: [String] = [],
        isPinned: Bool = false
    ) {
        self.id = id
        self.name = name
        self.urlString = urlString
        self.expectedStatus = expectedStatus
        self.timeoutSeconds = timeoutSeconds
        self.warningLatencyMs = warningLatencyMs
        self.tags = tags
        self.isPinned = isPinned
    }
}

public struct ProbeSample: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let targetID: String
    public let timestampISO8601: String
    public let statusCode: Int?
    public let latencyMs: Double
    public let payloadBytes: Int
    public let health: ProbeHealthState
    public let errorMessage: String?
    public let contentType: String?
    public let responseBodyPreview: String?

    public init(
        id: String = UUID().uuidString,
        targetID: String,
        timestampISO8601: String = ISO8601DateFormatter().string(from: Date()),
        statusCode: Int?,
        latencyMs: Double,
        payloadBytes: Int,
        health: ProbeHealthState,
        errorMessage: String? = nil,
        contentType: String? = nil,
        responseBodyPreview: String? = nil
    ) {
        self.id = id
        self.targetID = targetID
        self.timestampISO8601 = timestampISO8601
        self.statusCode = statusCode
        self.latencyMs = latencyMs
        self.payloadBytes = payloadBytes
        self.health = health
        self.errorMessage = errorMessage
        self.contentType = contentType
        self.responseBodyPreview = responseBodyPreview
    }
}

public struct LatencyStatistics: Codable, Equatable, Sendable {
    public let sampleCount: Int
    public let healthyCount: Int
    public let uptimePercent: Double
    public let minMs: Double
    public let p50Ms: Double
    public let p95Ms: Double
    public let p99Ms: Double
    public let maxMs: Double
    public let meanMs: Double
    public let jitterMs: Double

    public static let empty = LatencyStatistics(
        sampleCount: 0,
        healthyCount: 0,
        uptimePercent: 0,
        minMs: 0,
        p50Ms: 0,
        p95Ms: 0,
        p99Ms: 0,
        maxMs: 0,
        meanMs: 0,
        jitterMs: 0
    )
}

public enum EndpointProbeEngine {
    public static let defaultTargets: [EndpointTarget] = [
        EndpointTarget(
            id: "preset-ollama-local",
            name: "Local LLM Server",
            urlString: "http://127.0.0.1:11434/api/tags",
            expectedStatus: 200,
            timeoutSeconds: 4.0,
            warningLatencyMs: 120.0,
            tags: ["GPU", "LLM", "LAN"],
            isPinned: true
        ),
        EndpointTarget(
            id: "preset-symon-portal",
            name: "SymonStack Portal Health",
            urlString: "https://symoneural.com/api/health",
            expectedStatus: 200,
            timeoutSeconds: 6.0,
            warningLatencyMs: 350.0,
            tags: ["TLS", "SymonControl"],
            isPinned: true
        ),
        EndpointTarget(
            id: "preset-homelab-gateway",
            name: "Homelab Reverse Proxy",
            urlString: "https://192.168.1.10/healthz",
            expectedStatus: 200,
            timeoutSeconds: 4.0,
            warningLatencyMs: 150.0,
            tags: ["LAN", "TLS"],
            isPinned: false
        ),
        EndpointTarget(
            id: "preset-metrics-node",
            name: "Prometheus Metrics",
            urlString: "http://127.0.0.1:9090/-/healthy",
            expectedStatus: 200,
            timeoutSeconds: 4.0,
            warningLatencyMs: 100.0,
            tags: ["Metrics", "LAN"],
            isPinned: false
        ),
    ]

    public static func validateURL(_ raw: String) throws -> URL {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              let url = URL(string: trimmed),
              let scheme = url.scheme?.lowercased(),
              let host = url.host,
              !host.isEmpty else {
            throw EndpointProbeError.invalidURL(raw)
        }
        guard scheme == "http" || scheme == "https" else {
            throw EndpointProbeError.unsupportedScheme(scheme)
        }
        return url
    }

    public static func classifyHost(_ urlString: String) -> NetworkScope {
        guard let url = try? validateURL(urlString),
              let host = url.host?.lowercased() else {
            return .invalid
        }
        if host == "localhost" || host == "127.0.0.1" || host == "::1" || host.hasPrefix("127.") {
            return .loopback
        }
        if host.hasSuffix(".local") || host.hasSuffix(".lan") || host.hasSuffix(".home") || host.hasSuffix(".internal") {
            return .privateLAN
        }
        if host.hasPrefix("fe80:") || host.hasPrefix("fc") || host.hasPrefix("fd") {
            return .privateLAN
        }
        let octets = host.split(separator: ".").compactMap { Int($0) }
        if octets.count == 4 && octets.allSatisfy({ (0...255).contains($0) }) {
            let a = octets[0]
            let b = octets[1]
            if a == 10 { return .privateLAN }
            if a == 172 && (16...31).contains(b) { return .privateLAN }
            if a == 192 && b == 168 { return .privateLAN }
            if a == 100 && (64...127).contains(b) { return .privateLAN } // CGNAT / Tailscale
            if a == 169 && b == 254 { return .privateLAN } // Link-local
        }
        return .publicInternet
    }

    public static func evaluateHealth(
        statusCode: Int?,
        expectedStatus: Int,
        latencyMs: Double,
        warningLatencyMs: Double,
        errorMessage: String?
    ) -> ProbeHealthState {
        if let err = errorMessage, !err.isEmpty {
            return .down
        }
        guard let statusCode else {
            return .down
        }
        if statusCode != expectedStatus {
            if (200...399).contains(statusCode) {
                return .degraded
            }
            return .down
        }
        if latencyMs > warningLatencyMs {
            return .degraded
        }
        return .healthy
    }

    public static func percentile(_ sortedValues: [Double], p: Double) -> Double {
        guard !sortedValues.isEmpty else { return 0 }
        let clamped = min(max(p, 0.0), 100.0)
        if sortedValues.count == 1 { return sortedValues[0] }
        let rank = (clamped / 100.0) * Double(sortedValues.count - 1)
        let lower = Int(floor(rank))
        let upper = Int(ceil(rank))
        if lower == upper {
            return sortedValues[lower]
        }
        let weight = rank - Double(lower)
        return sortedValues[lower] * (1.0 - weight) + sortedValues[upper] * weight
    }

    public static func computeStatistics(from samples: [ProbeSample]) -> LatencyStatistics {
        guard !samples.isEmpty else { return .empty }
        let healthyCount = samples.filter { $0.health != .down }.count
        let uptimePercent = (Double(healthyCount) / Double(samples.count)) * 100.0

        let latencies = samples.map(\.latencyMs)
        let sorted = latencies.sorted()
        let mean = latencies.reduce(0.0, +) / Double(latencies.count)

        var jitterSum = 0.0
        if latencies.count > 1 {
            for idx in 1..<latencies.count {
                jitterSum += abs(latencies[idx] - latencies[idx - 1])
            }
        }
        let jitter = latencies.count > 1 ? jitterSum / Double(latencies.count - 1) : 0.0

        return LatencyStatistics(
            sampleCount: samples.count,
            healthyCount: healthyCount,
            uptimePercent: uptimePercent,
            minMs: sorted.first ?? 0,
            p50Ms: percentile(sorted, p: 50),
            p95Ms: percentile(sorted, p: 95),
            p99Ms: percentile(sorted, p: 99),
            maxMs: sorted.last ?? 0,
            meanMs: mean,
            jitterMs: jitter
        )
    }

    public static func probe(target: EndpointTarget, session: URLSession = .shared) async -> ProbeSample {
        let nowISO = ISO8601DateFormatter().string(from: Date())
        let url: URL
        do {
            url = try validateURL(target.urlString)
        } catch {
            return ProbeSample(
                targetID: target.id,
                timestampISO8601: nowISO,
                statusCode: nil,
                latencyMs: 0,
                payloadBytes: 0,
                health: .down,
                errorMessage: error.localizedDescription
            )
        }

        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = max(1.0, target.timeoutSeconds)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json, text/plain;q=0.9, */*;q=0.8", forHTTPHeaderField: "Accept")

        let start = Date()
        do {
            let (data, response) = try await session.data(for: request)
            let elapsedMs = max(0.01, Date().timeIntervalSince(start) * 1000.0)
            let http = response as? HTTPURLResponse
            let status = http?.statusCode
            let contentType = http?.value(forHTTPHeaderField: "Content-Type")
            let preview: String?
            if let text = String(data: data.prefix(8192), encoding: .utf8), !text.isEmpty {
                preview = text
            } else {
                preview = nil
            }
            let health = evaluateHealth(
                statusCode: status,
                expectedStatus: target.expectedStatus,
                latencyMs: elapsedMs,
                warningLatencyMs: target.warningLatencyMs,
                errorMessage: nil
            )
            return ProbeSample(
                targetID: target.id,
                timestampISO8601: nowISO,
                statusCode: status,
                latencyMs: elapsedMs,
                payloadBytes: data.count,
                health: health,
                errorMessage: nil,
                contentType: contentType,
                responseBodyPreview: preview
            )
        } catch {
            let elapsedMs = max(0.01, Date().timeIntervalSince(start) * 1000.0)
            return ProbeSample(
                targetID: target.id,
                timestampISO8601: nowISO,
                statusCode: nil,
                latencyMs: elapsedMs,
                payloadBytes: 0,
                health: .down,
                errorMessage: error.localizedDescription
            )
        }
    }
}
