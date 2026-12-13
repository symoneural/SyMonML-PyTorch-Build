// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum SigilPresetShape: String, CaseIterable, Codable, Sendable, Identifiable {
    case orbitalHex
    case starCompass
    case wavePulse
    case prismCrest
    case circuitRing
    case shieldMark

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .orbitalHex: return "Orbital Hex"
        case .starCompass: return "Star Compass"
        case .wavePulse: return "Wave Pulse"
        case .prismCrest: return "Prism Crest"
        case .circuitRing: return "Circuit Ring"
        case .shieldMark: return "Shield Mark"
        }
    }
}

public enum SigilPalettePreset: String, CaseIterable, Codable, Sendable, Identifiable {
    case symonEmerald
    case brassAmber
    case crimsonInk
    case frostSlate
    case monochromeChalk

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .symonEmerald: return "Symon Emerald"
        case .brassAmber: return "Brass Amber"
        case .crimsonInk: return "Crimson Ink"
        case .frostSlate: return "Frost Slate"
        case .monochromeChalk: return "Chalk Mono"
        }
    }

    public var primaryHex: String {
        switch self {
        case .symonEmerald: return "#2DBE60"
        case .brassAmber: return "#E5A03C"
        case .crimsonInk: return "#E05A47"
        case .frostSlate: return "#5DB7DE"
        case .monochromeChalk: return "#ECEAE4"
        }
    }

    public var accentHex: String {
        switch self {
        case .symonEmerald: return "#E5A03C"
        case .brassAmber: return "#2DBE60"
        case .crimsonInk: return "#ECEAE4"
        case .frostSlate: return "#ECEAE4"
        case .monochromeChalk: return "#A8A49B"
        }
    }

    public var backingHex: String { "#1E1E1C" }
}

public struct SigilPoint: Equatable, Codable, Sendable {
    public let x: Double
    public let y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

public struct SigilStrokePath: Equatable, Sendable {
    public let points: [SigilPoint]
    public let closed: Bool
    public let lineWidth: Double
    public let useAccentColor: Bool

    public init(points: [SigilPoint], closed: Bool, lineWidth: Double, useAccentColor: Bool = false) {
        self.points = points
        self.closed = closed
        self.lineWidth = lineWidth
        self.useAccentColor = useAccentColor
    }
}

public struct SigilDesign: Codable, Equatable, Sendable {
    public var title: String
    public var shape: SigilPresetShape
    public var palette: SigilPalettePreset
    public var sides: Int
    public var rings: Int
    public var rotationDegrees: Double
    public var strokeWidth: Double
    public var dieCutBorderWidth: Double
    public var includeBackingDisc: Bool

    public init(
        title: String = "Orbital Sigil",
        shape: SigilPresetShape = .orbitalHex,
        palette: SigilPalettePreset = .symonEmerald,
        sides: Int = 6,
        rings: Int = 2,
        rotationDegrees: Double = 0,
        strokeWidth: Double = 14,
        dieCutBorderWidth: Double = 12,
        includeBackingDisc: Bool = true
    ) {
        self.title = title
        self.shape = shape
        self.palette = palette
        self.sides = max(3, min(12, sides))
        self.rings = max(1, min(4, rings))
        self.rotationDegrees = rotationDegrees
        self.strokeWidth = max(4, min(32, strokeWidth))
        self.dieCutBorderWidth = max(0, min(28, dieCutBorderWidth))
        self.includeBackingDisc = includeBackingDisc
    }
}

public enum SigilGeometryEngine {
    public static func polygonPoints(
        sides: Int,
        radius: Double,
        center: SigilPoint,
        rotationDegrees: Double = 0
    ) -> [SigilPoint] {
        let count = max(3, min(24, sides))
        let rotRad = (rotationDegrees - 90.0) * .pi / 180.0
        return (0..<count).map { idx in
            let theta = rotRad + (Double(idx) * 2.0 * .pi / Double(count))
            return SigilPoint(
                x: center.x + radius * cos(theta),
                y: center.y + radius * sin(theta)
            )
        }
    }

    public static func strokePaths(for design: SigilDesign, canvasSize: Double = 512) -> [SigilStrokePath] {
        let c = SigilPoint(x: canvasSize / 2.0, y: canvasSize / 2.0)
        let maxR = canvasSize * 0.34
        let clampedSides = max(3, min(12, design.sides))
        let clampedRings = max(1, min(4, design.rings))
        let sw = max(4.0, min(32.0, design.strokeWidth))
        var paths: [SigilStrokePath] = []

        switch design.shape {
        case .orbitalHex:
            for rIdx in 0..<clampedRings {
                let scale = 1.0 - (Double(rIdx) * 0.24)
                let rot = design.rotationDegrees + (rIdx % 2 == 1 ? 180.0 / Double(clampedSides) : 0.0)
                let pts = polygonPoints(sides: clampedSides, radius: maxR * scale, center: c, rotationDegrees: rot)
                paths.append(SigilStrokePath(points: pts, closed: true, lineWidth: sw, useAccentColor: rIdx > 0))
            }
        case .starCompass:
            let outer = polygonPoints(sides: clampedSides, radius: maxR, center: c, rotationDegrees: design.rotationDegrees)
            let inner = polygonPoints(sides: clampedSides, radius: maxR * 0.42, center: c, rotationDegrees: design.rotationDegrees + 180.0 / Double(clampedSides))
            var interleaved: [SigilPoint] = []
            for i in 0..<outer.count {
                interleaved.append(outer[i])
                interleaved.append(inner[i])
            }
            paths.append(SigilStrokePath(points: interleaved, closed: true, lineWidth: sw, useAccentColor: false))
            if clampedRings > 1 {
                let core = polygonPoints(sides: clampedSides, radius: maxR * 0.28, center: c, rotationDegrees: design.rotationDegrees)
                paths.append(SigilStrokePath(points: core, closed: true, lineWidth: max(4.0, sw * 0.72), useAccentColor: true))
            }
        case .wavePulse:
            let count = 32
            for band in 0..<clampedRings {
                let yOff = (Double(band) - Double(clampedRings - 1) / 2.0) * (canvasSize * 0.14)
                var pts: [SigilPoint] = []
                for step in 0...count {
                    let t = Double(step) / Double(count)
                    let x = canvasSize * 0.18 + t * (canvasSize * 0.64)
                    let freq = Double(clampedSides) * .pi
                    let phase = design.rotationDegrees * .pi / 180.0
                    let env = sin(.pi * t)
                    let y = c.y + yOff + sin(t * freq + phase) * (canvasSize * 0.11 * env)
                    pts.append(SigilPoint(x: x, y: y))
                }
                paths.append(SigilStrokePath(points: pts, closed: false, lineWidth: sw, useAccentColor: band % 2 == 1))
            }
        case .prismCrest:
            let outer = polygonPoints(sides: max(3, min(6, clampedSides)), radius: maxR, center: c, rotationDegrees: design.rotationDegrees)
            paths.append(SigilStrokePath(points: outer, closed: true, lineWidth: sw, useAccentColor: false))
            for idx in 0..<outer.count where idx < clampedRings + 2 {
                paths.append(SigilStrokePath(points: [c, outer[idx]], closed: false, lineWidth: max(4.0, sw * 0.75), useAccentColor: true))
            }
        case .circuitRing:
            let outer = polygonPoints(sides: max(6, clampedSides * 2), radius: maxR, center: c, rotationDegrees: design.rotationDegrees)
            paths.append(SigilStrokePath(points: outer, closed: true, lineWidth: sw, useAccentColor: false))
            let mid = polygonPoints(sides: max(4, clampedSides), radius: maxR * 0.56, center: c, rotationDegrees: -design.rotationDegrees)
            paths.append(SigilStrokePath(points: mid, closed: true, lineWidth: max(4.0, sw * 0.8), useAccentColor: true))
            for i in stride(from: 0, to: min(outer.count, mid.count * 2), by: 2) {
                let mIdx = min(mid.count - 1, i / 2)
                paths.append(SigilStrokePath(points: [mid[mIdx], outer[i]], closed: false, lineWidth: max(4.0, sw * 0.6), useAccentColor: true))
            }
        case .shieldMark:
            let s = maxR
            let pts = [
                SigilPoint(x: c.x - s * 0.72, y: c.y - s * 0.84),
                SigilPoint(x: c.x + s * 0.72, y: c.y - s * 0.84),
                SigilPoint(x: c.x + s * 0.72, y: c.y + s * 0.08),
                SigilPoint(x: c.x, y: c.y + s * 0.96),
                SigilPoint(x: c.x - s * 0.72, y: c.y + s * 0.08),
            ]
            paths.append(SigilStrokePath(points: pts, closed: true, lineWidth: sw, useAccentColor: false))
            if clampedRings > 1 {
                let innerCheck = [
                    SigilPoint(x: c.x - s * 0.34, y: c.y - s * 0.04),
                    SigilPoint(x: c.x - s * 0.06, y: c.y + s * 0.28),
                    SigilPoint(x: c.x + s * 0.40, y: c.y - s * 0.34),
                ]
                paths.append(SigilStrokePath(points: innerCheck, closed: false, lineWidth: sw, useAccentColor: true))
            }
        }
        return paths
    }

    public static func exportSVG(for design: SigilDesign, size: Int = 512) -> String {
        let sz = Double(max(128, size))
        let paths = strokePaths(for: design, canvasSize: sz)
        let titleSafe = design.title
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        var out: [String] = [
            "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 \(size) \(size)\" width=\"\(size)\" height=\"\(size)\">",
            "  <title>\(titleSafe)</title>",
        ]
        if design.dieCutBorderWidth > 0 {
            let dieR = String(format: "%.1f", sz * 0.44)
            let dieW = String(format: "%.1f", design.dieCutBorderWidth * 2.0)
            out.append("  <circle cx=\"\(Int(sz / 2))\" cy=\"\(Int(sz / 2))\" r=\"\(dieR)\" fill=\"\(design.palette.backingHex)\" stroke=\"#ECEAE4\" stroke-width=\"\(dieW)\"/>")
        } else if design.includeBackingDisc {
            let r = String(format: "%.1f", sz * 0.44)
            out.append("  <circle cx=\"\(Int(sz / 2))\" cy=\"\(Int(sz / 2))\" r=\"\(r)\" fill=\"\(design.palette.backingHex)\"/>")
        }
        for p in paths {
            guard !p.points.isEmpty else { continue }
            let col = p.useAccentColor ? design.palette.accentHex : design.palette.primaryHex
            let lw = String(format: "%.1f", p.lineWidth)
            let coordStr = p.points.enumerated().map { idx, pt -> String in
                let prefix = idx == 0 ? "M" : "L"
                return "\(prefix)\(String(format: "%.1f", pt.x)),\(String(format: "%.1f", pt.y))"
            }.joined(separator: " ") + (p.closed ? " Z" : "")
            out.append("  <path d=\"\(coordStr)\" fill=\"none\" stroke=\"\(col)\" stroke-width=\"\(lw)\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>")
        }
        out.append("</svg>\n")
        return out.joined(separator: "\n")
    }
}
