// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum AspectCropError: Error, LocalizedError, Sendable, Equatable {
    case invalidSourceDimensions
    case invalidAspectRatio
    case invalidInset
    case rectOutOfBounds
    case invalidBufferSize

    public var errorDescription: String? {
        switch self {
        case .invalidSourceDimensions:
            return "Source image dimensions must be positive."
        case .invalidAspectRatio:
            return "Aspect ratio width and height must be positive."
        case .invalidInset:
            return "Inset percentage must be between 0% and 40%."
        case .rectOutOfBounds:
            return "Requested crop rectangle exceeds source image bounds."
        case .invalidBufferSize:
            return "RGBA buffer size does not match width × height × 4."
        }
    }
}

public enum CropCategory: String, CaseIterable, Codable, Sendable, Identifiable {
    case marketplace
    case print
    case social

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .marketplace: return "Marketplace"
        case .print: return "Print"
        case .social: return "Social"
        }
    }
}

public enum CropAnchor: String, CaseIterable, Codable, Sendable, Identifiable {
    case center
    case top
    case bottom
    case left
    case right

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .center: return "Center"
        case .top: return "Top"
        case .bottom: return "Bottom"
        case .left: return "Left"
        case .right: return "Right"
        }
    }
}

public struct PrintDimensionsInches: Codable, Sendable, Equatable {
    public let width: Double
    public let height: Double

    public init(width: Double, height: Double) {
        self.width = width
        self.height = height
    }
}

public struct CropPreset: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public let name: String
    public let platformHint: String
    public let category: CropCategory
    public let aspectWidth: Double
    public let aspectHeight: Double
    public let recommendedMinPixels: Int
    public let targetPrintInches: PrintDimensionsInches?

    public init(
        id: String,
        name: String,
        platformHint: String,
        category: CropCategory,
        aspectWidth: Double,
        aspectHeight: Double,
        recommendedMinPixels: Int,
        targetPrintInches: PrintDimensionsInches? = nil
    ) {
        self.id = id
        self.name = name
        self.platformHint = platformHint
        self.category = category
        self.aspectWidth = aspectWidth
        self.aspectHeight = aspectHeight
        self.recommendedMinPixels = recommendedMinPixels
        self.targetPrintInches = targetPrintInches
    }

    public var ratioLabel: String {
        let w = aspectWidth.truncatingRemainder(dividingBy: 1) == 0 ? "\(Int(aspectWidth))" : String(format: "%.1f", aspectWidth)
        let h = aspectHeight.truncatingRemainder(dividingBy: 1) == 0 ? "\(Int(aspectHeight))" : String(format: "%.1f", aspectHeight)
        return "\(w):\(h)"
    }
}

public struct PixelRect: Codable, Sendable, Equatable {
    public let x: Int
    public let y: Int
    public let width: Int
    public let height: Int

    public init(x: Int, y: Int, width: Int, height: Int) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }
}

public struct NormalizedRect: Codable, Sendable, Equatable {
    public let x: Double
    public let y: Double
    public let width: Double
    public let height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }
}

public struct BatchCropSpec: Identifiable, Codable, Sendable, Equatable {
    public var id: String { preset.id }
    public let preset: CropPreset
    public let pixelRect: PixelRect
    public let normalizedRect: NormalizedRect
    public let retainedAreaPercent: Double
    public let effectiveDPI: Double?
    public let qualityWarning: String?
}

/// Pure-Foundation aspect ratio calculator, batch crop planner, and RGBA pixel cropper.
public enum AspectCropEngine {
    public static let standardPresets: [CropPreset] = [
        CropPreset(
            id: "marketplace_square",
            name: "1:1 Square",
            platformHint: "Poshmark · Depop · Mercari",
            category: .marketplace,
            aspectWidth: 1,
            aspectHeight: 1,
            recommendedMinPixels: 1080
        ),
        CropPreset(
            id: "marketplace_4x3",
            name: "4:3 Listing",
            platformHint: "eBay · Etsy · Craigslist",
            category: .marketplace,
            aspectWidth: 4,
            aspectHeight: 3,
            recommendedMinPixels: 1200
        ),
        CropPreset(
            id: "marketplace_4x5",
            name: "4:5 Portrait",
            platformHint: "Etsy Mobile · Grailed",
            category: .marketplace,
            aspectWidth: 4,
            aspectHeight: 5,
            recommendedMinPixels: 1080
        ),
        CropPreset(
            id: "social_9x16",
            name: "9:16 Story",
            platformHint: "Stories · Reels · Shorts",
            category: .social,
            aspectWidth: 9,
            aspectHeight: 16,
            recommendedMinPixels: 1080
        ),
        CropPreset(
            id: "print_4x6",
            name: "4×6 Print",
            platformHint: "Standard Photo Print (2:3)",
            category: .print,
            aspectWidth: 2,
            aspectHeight: 3,
            recommendedMinPixels: 1200,
            targetPrintInches: PrintDimensionsInches(width: 4, height: 6)
        ),
        CropPreset(
            id: "print_5x7",
            name: "5×7 Print",
            platformHint: "Framed Photo Print",
            category: .print,
            aspectWidth: 5,
            aspectHeight: 7,
            recommendedMinPixels: 1500,
            targetPrintInches: PrintDimensionsInches(width: 5, height: 7)
        ),
        CropPreset(
            id: "print_8x10",
            name: "8×10 Print",
            platformHint: "Studio / Wall Print (4:5)",
            category: .print,
            aspectWidth: 4,
            aspectHeight: 5,
            recommendedMinPixels: 2400,
            targetPrintInches: PrintDimensionsInches(width: 8, height: 10)
        ),
        CropPreset(
            id: "print_passport",
            name: "2×2 Passport",
            platformHint: "ID / Visa Square (1:1)",
            category: .print,
            aspectWidth: 1,
            aspectHeight: 1,
            recommendedMinPixels: 600,
            targetPrintInches: PrintDimensionsInches(width: 2, height: 2)
        ),
    ]

    public static func calculateCrop(
        sourceWidth: Int,
        sourceHeight: Int,
        aspectWidth: Double,
        aspectHeight: Double,
        anchor: CropAnchor = .center,
        insetPercent: Double = 0.0
    ) throws -> PixelRect {
        guard sourceWidth > 0, sourceHeight > 0 else {
            throw AspectCropError.invalidSourceDimensions
        }
        guard aspectWidth > 0, aspectHeight > 0 else {
            throw AspectCropError.invalidAspectRatio
        }
        guard insetPercent >= 0.0 && insetPercent <= 40.0 else {
            throw AspectCropError.invalidInset
        }

        let targetRatio = aspectWidth / aspectHeight
        let sourceRatio = Double(sourceWidth) / Double(sourceHeight)

        var cropW: Double
        var cropH: Double
        if sourceRatio > targetRatio {
            cropH = Double(sourceHeight)
            cropW = cropH * targetRatio
        } else {
            cropW = Double(sourceWidth)
            cropH = cropW / targetRatio
        }

        let scale = 1.0 - (insetPercent / 100.0)
        let w = max(1, min(sourceWidth, Int((cropW * scale).rounded())))
        let h = max(1, min(sourceHeight, Int((cropH * scale).rounded())))

        let maxX = sourceWidth - w
        let maxY = sourceHeight - h

        let x: Int
        let y: Int
        switch anchor {
        case .center:
            x = maxX / 2
            y = maxY / 2
        case .top:
            x = maxX / 2
            y = 0
        case .bottom:
            x = maxX / 2
            y = maxY
        case .left:
            x = 0
            y = maxY / 2
        case .right:
            x = maxX
            y = maxY / 2
        }

        return PixelRect(x: x, y: y, width: w, height: h)
    }

    public static func batchPlan(
        sourceWidth: Int,
        sourceHeight: Int,
        presets: [CropPreset],
        anchor: CropAnchor = .center,
        insetPercent: Double = 0.0
    ) throws -> [BatchCropSpec] {
        guard sourceWidth > 0, sourceHeight > 0 else {
            throw AspectCropError.invalidSourceDimensions
        }
        let sourceArea = Double(sourceWidth * sourceHeight)

        return try presets.map { preset in
            let rect = try calculateCrop(
                sourceWidth: sourceWidth,
                sourceHeight: sourceHeight,
                aspectWidth: preset.aspectWidth,
                aspectHeight: preset.aspectHeight,
                anchor: anchor,
                insetPercent: insetPercent
            )
            let norm = NormalizedRect(
                x: Double(rect.x) / Double(sourceWidth),
                y: Double(rect.y) / Double(sourceHeight),
                width: Double(rect.width) / Double(sourceWidth),
                height: Double(rect.height) / Double(sourceHeight)
            )
            let retained = (Double(rect.width * rect.height) / sourceArea) * 100.0

            var dpi: Double?
            var warning: String?
            if let printIn = preset.targetPrintInches {
                let dpiW = Double(rect.width) / printIn.width
                let dpiH = Double(rect.height) / printIn.height
                let effective = min(dpiW, dpiH)
                dpi = effective
                if effective < 200 {
                    warning = "Low print resolution (\(Int(effective.rounded())) DPI; 300 DPI recommended)"
                } else if effective < 300 {
                    warning = "Moderate print resolution (\(Int(effective.rounded())) DPI)"
                }
            } else if max(rect.width, rect.height) < preset.recommendedMinPixels {
                warning = "Below recommended \(preset.recommendedMinPixels)px listing edge"
            }

            return BatchCropSpec(
                preset: preset,
                pixelRect: rect,
                normalizedRect: norm,
                retainedAreaPercent: retained,
                effectiveDPI: dpi,
                qualityWarning: warning
            )
        }
    }

    public static func cropRGBA(
        bytes: [UInt8],
        sourceWidth: Int,
        sourceHeight: Int,
        rect: PixelRect
    ) throws -> [UInt8] {
        guard sourceWidth > 0, sourceHeight > 0 else {
            throw AspectCropError.invalidSourceDimensions
        }
        guard bytes.count == sourceWidth * sourceHeight * 4 else {
            throw AspectCropError.invalidBufferSize
        }
        guard rect.x >= 0, rect.y >= 0, rect.width > 0, rect.height > 0,
              rect.x + rect.width <= sourceWidth,
              rect.y + rect.height <= sourceHeight else {
            throw AspectCropError.rectOutOfBounds
        }

        var out = [UInt8](repeating: 0, count: rect.width * rect.height * 4)
        let srcStride = sourceWidth * 4
        let dstStride = rect.width * 4

        for row in 0..<rect.height {
            let srcStart = (rect.y + row) * srcStride + rect.x * 4
            let dstStart = row * dstStride
            out.replaceSubrange(dstStart..<(dstStart + dstStride), with: bytes[srcStart..<(srcStart + dstStride)])
        }

        return out
    }
}
