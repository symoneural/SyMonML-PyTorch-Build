// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum SigilKeyColorMode: String, CaseIterable, Codable, Sendable, Identifiable {
    case autoCorners
    case studioGreen
    case studioMagenta
    case studioWhite

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .autoCorners: return "Auto Corners"
        case .studioGreen: return "Studio Green"
        case .studioMagenta: return "Magenta"
        case .studioWhite: return "White Field"
        }
    }
}

public struct SigilRGB: Equatable, Sendable {
    public let r: UInt8
    public let g: UInt8
    public let b: UInt8

    public init(r: UInt8, g: UInt8, b: UInt8) {
        self.r = r
        self.g = g
        self.b = b
    }
}

public struct SigilMatteOptions: Equatable, Sendable {
    public var keyMode: SigilKeyColorMode
    public var tolerance: Int
    public var featherRadius: Int
    public var despillStrength: Double
    public var dieCutBorderPixels: Int

    public init(
        keyMode: SigilKeyColorMode = .autoCorners,
        tolerance: Int = 72,
        featherRadius: Int = 1,
        despillStrength: Double = 0.85,
        dieCutBorderPixels: Int = 0
    ) {
        self.keyMode = keyMode
        self.tolerance = max(12, min(180, tolerance))
        self.featherRadius = max(0, min(3, featherRadius))
        self.despillStrength = max(0.0, min(1.0, despillStrength))
        self.dieCutBorderPixels = max(0, min(24, dieCutBorderPixels))
    }
}

public struct SigilMatteResult: Equatable, Sendable {
    public let rgbaBytes: [UInt8]
    public let width: Int
    public let height: Int
    public let sampledKeyColor: SigilRGB
    public let subjectFraction: Double
    public let opaquePixelCount: Int
    public let isDegenerate: Bool

    public init(
        rgbaBytes: [UInt8],
        width: Int,
        height: Int,
        sampledKeyColor: SigilRGB,
        subjectFraction: Double,
        opaquePixelCount: Int,
        isDegenerate: Bool
    ) {
        self.rgbaBytes = rgbaBytes
        self.width = width
        self.height = height
        self.sampledKeyColor = sampledKeyColor
        self.subjectFraction = subjectFraction
        self.opaquePixelCount = opaquePixelCount
        self.isDegenerate = isDegenerate
    }
}

/// Offline transparent sticker keyer derived from Symon's border-connected matte design:
/// 1) Only background pixels connected to image borders are keyed out (preserving interior holes).
/// 2) Perimeter straight-color despill strips halo tint cleanly without desaturating interior artwork.
/// 3) Optional die-cut border composites an off-white vinyl edge around foreground pixels.
public enum SigilMatteEngine {
    public static func inferKeyColor(rgba: [UInt8], width: Int, height: Int, mode: SigilKeyColorMode) -> SigilRGB {
        switch mode {
        case .studioGreen:
            return SigilRGB(r: 0, g: 255, b: 0)
        case .studioMagenta:
            return SigilRGB(r: 255, g: 0, b: 255)
        case .studioWhite:
            return SigilRGB(r: 255, g: 255, b: 255)
        case .autoCorners:
            guard width > 0, height > 0, rgba.count >= width * height * 4 else {
                return SigilRGB(r: 0, g: 255, b: 0)
            }
            let coords = [
                (0, 0),
                (width - 1, 0),
                (0, height - 1),
                (width - 1, height - 1),
            ]
            var rSum = 0, gSum = 0, bSum = 0
            for (x, y) in coords {
                let i = (y * width + x) * 4
                rSum += Int(rgba[i])
                gSum += Int(rgba[i + 1])
                bSum += Int(rgba[i + 2])
            }
            return SigilRGB(r: UInt8(rSum / 4), g: UInt8(gSum / 4), b: UInt8(bSum / 4))
        }
    }

    @inline(__always)
    private static func channelDistance(r: Int, g: Int, b: Int, key: SigilRGB) -> Int {
        abs(r - Int(key.r)) + abs(g - Int(key.g)) + abs(b - Int(key.b))
    }

    public static func process(rgba: [UInt8], width: Int, height: Int, options: SigilMatteOptions = SigilMatteOptions()) -> SigilMatteResult {
        let totalPixels = max(0, width * height)
        guard width > 0, height > 0, totalPixels > 0, rgba.count == totalPixels * 4 else {
            return SigilMatteResult(
                rgbaBytes: rgba,
                width: width,
                height: height,
                sampledKeyColor: SigilRGB(r: 0, g: 0, b: 0),
                subjectFraction: 0,
                opaquePixelCount: 0,
                isDegenerate: true
            )
        }

        let key = inferKeyColor(rgba: rgba, width: width, height: height, mode: options.keyMode)
        let thresholdSum = options.tolerance * 3

        // Border-connected BFS ensures enclosed areas (eyes, highlights, centers matching background hue)
        // never get punched out by global thresholding.
        var isBackground = [Bool](repeating: false, count: totalPixels)
        var queue = [Int]()
        queue.reserveCapacity(width * 2 + height * 2)

        func tryEnqueue(_ idx: Int) {
            guard !isBackground[idx] else { return }
            let base = idx * 4
            let a = Int(rgba[base + 3])
            if a < 16 {
                isBackground[idx] = true
                queue.append(idx)
                return
            }
            let dist = channelDistance(r: Int(rgba[base]), g: Int(rgba[base + 1]), b: Int(rgba[base + 2]), key: key)
            if dist <= thresholdSum {
                isBackground[idx] = true
                queue.append(idx)
            }
        }

        for x in 0..<width {
            tryEnqueue(x)
            tryEnqueue((height - 1) * width + x)
        }
        for y in 0..<height {
            tryEnqueue(y * width)
            tryEnqueue(y * width + (width - 1))
        }

        var head = 0
        while head < queue.count {
            let cur = queue[head]
            head += 1
            let x = cur % width
            let y = cur / width
            if x > 0 { tryEnqueue(cur - 1) }
            if x + 1 < width { tryEnqueue(cur + 1) }
            if y > 0 { tryEnqueue(cur - width) }
            if y + 1 < height { tryEnqueue(cur + width) }
        }

        var out = rgba
        for idx in 0..<totalPixels {
            let base = idx * 4
            if isBackground[idx] {
                out[base + 3] = 0
            }
        }

        // Edge band: despill + light feather strictly on foreground pixels touching background
        let nearDist = max(30, Int(Double(thresholdSum) * 0.75))
        let farDist = max(nearDist + 60, thresholdSum + 140)
        for y in 0..<height {
            for x in 0..<width {
                let idx = y * width + x
                if isBackground[idx] { continue }
                let touchesBg = (x > 0 && isBackground[idx - 1])
                    || (x + 1 < width && isBackground[idx + 1])
                    || (y > 0 && isBackground[idx - width])
                    || (y + 1 < height && isBackground[idx + width])
                guard touchesBg else { continue }

                let base = idx * 4
                let r = Int(out[base])
                let g = Int(out[base + 1])
                let b = Int(out[base + 2])
                let dist = channelDistance(r: r, g: g, b: b, key: key)

                if options.despillStrength > 0 {
                    let s = options.despillStrength
                    if Int(key.g) > Int(key.r) + 40 && Int(key.g) > Int(key.b) + 40 {
                        let ceiling = max(r, b)
                        if g > ceiling {
                            out[base + 1] = UInt8(max(0, min(255, Int(Double(g) - Double(g - ceiling) * s))))
                        }
                    } else if Int(key.r) > 180 && Int(key.b) > 180 && Int(key.g) < 80 {
                        let ceiling = max(g, Int((r + b) / 4))
                        let avgRB = (r + b) / 2
                        if avgRB > g + 60 {
                            let shift = Int(Double(avgRB - ceiling) * s * 0.45)
                            out[base] = UInt8(max(0, r - shift))
                            out[base + 2] = UInt8(max(0, b - shift))
                        }
                    }
                }

                if options.featherRadius > 0 && dist < farDist {
                    let t = Double(max(0, dist - nearDist)) / Double(max(1, farDist - nearDist))
                    let origA = Int(out[base + 3])
                    let damped = Int(Double(origA) * max(0.35, min(1.0, t)))
                    out[base + 3] = UInt8(max(0, min(255, damped)))
                }
            }
        }

        if options.dieCutBorderPixels > 0 {
            out = applyDieCutBorder(rgba: out, width: width, height: height, radius: options.dieCutBorderPixels)
        }

        var opaque = 0
        for idx in 0..<totalPixels where out[idx * 4 + 3] >= 128 {
            opaque += 1
        }
        let frac = Double(opaque) / Double(totalPixels)
        let degenerate = frac < 0.015 || frac > 0.985

        return SigilMatteResult(
            rgbaBytes: out,
            width: width,
            height: height,
            sampledKeyColor: key,
            subjectFraction: frac,
            opaquePixelCount: opaque,
            isDegenerate: degenerate
        )
    }

    public static func applyDieCutBorder(
        rgba: [UInt8],
        width: Int,
        height: Int,
        radius: Int,
        borderColor: SigilRGB = SigilRGB(r: 236, g: 234, b: 228)
    ) -> [UInt8] {
        let total = width * height
        guard radius > 0, width > 0, height > 0, rgba.count == total * 4 else { return rgba }
        var out = rgba
        var mask = [Bool](repeating: false, count: total)
        for i in 0..<total where rgba[i * 4 + 3] >= 140 {
            mask[i] = true
        }
        let r2 = radius * radius
        for y in 0..<height {
            for x in 0..<width {
                let idx = y * width + x
                if mask[idx] || rgba[idx * 4 + 3] >= 140 { continue }
                var found = false
                let y0 = max(0, y - radius)
                let y1 = min(height - 1, y + radius)
                let x0 = max(0, x - radius)
                let x1 = min(width - 1, x + radius)
                outer: for sy in y0...y1 {
                    let dy = sy - y
                    let dy2 = dy * dy
                    for sx in x0...x1 {
                        let dx = sx - x
                        if dx * dx + dy2 <= r2 && mask[sy * width + sx] {
                            found = true
                            break outer
                        }
                    }
                }
                if found {
                    let base = idx * 4
                    out[base] = borderColor.r
                    out[base + 1] = borderColor.g
                    out[base + 2] = borderColor.b
                    out[base + 3] = 248
                }
            }
        }
        return out
    }

    /// Generates an offline calibration synthetic sprite (emerald star emblem on chroma-green field)
    /// so reviewers and offline users can test transparency extraction immediately without photo access.
    public static func makeCalibrationSpriteRGBA(size: Int = 128) -> (rgba: [UInt8], width: Int, height: Int) {
        var bytes = [UInt8](repeating: 0, count: size * size * 4)
        let cx = Double(size) / 2.0
        let cy = Double(size) / 2.0
        let outerR = Double(size) * 0.34
        let innerR = Double(size) * 0.14
        for y in 0..<size {
            for x in 0..<size {
                let idx = (y * size + x) * 4
                let dx = Double(x) - cx
                let dy = Double(y) - cy
                let dist = sqrt(dx * dx + dy * dy)
                if dist <= innerR {
                    // Enclosed inner chroma hole matching background color (must stay opaque!)
                    bytes[idx] = 0
                    bytes[idx + 1] = 255
                    bytes[idx + 2] = 0
                    bytes[idx + 3] = 255
                } else if dist <= outerR {
                    bytes[idx] = 229
                    bytes[idx + 1] = 160
                    bytes[idx + 2] = 60
                    bytes[idx + 3] = 255
                } else {
                    bytes[idx] = 0
                    bytes[idx + 1] = 255
                    bytes[idx + 2] = 0
                    bytes[idx + 3] = 255
                }
            }
        }
        return (bytes, size, size)
    }
}
