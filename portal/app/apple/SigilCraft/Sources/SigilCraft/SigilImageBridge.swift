// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import SigilCraftCore

#if canImport(UIKit)
import UIKit
import CoreGraphics

enum SigilImageBridge {
    static func rgbaBytes(from image: UIImage, maxDimension: Int = 512) -> (rgba: [UInt8], width: Int, height: Int)? {
        guard let cg = image.cgImage else { return nil }
        let origW = cg.width
        let origH = cg.height
        guard origW > 0, origH > 0 else { return nil }

        let scale = min(1.0, Double(maxDimension) / Double(max(origW, origH)))
        let w = max(16, Int((Double(origW) * scale).rounded()))
        let h = max(16, Int((Double(origH) * scale).rounded()))

        var bytes = [UInt8](repeating: 0, count: w * h * 4)
        guard let cs = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
        let bitmapInfo = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue
        let ok = bytes.withUnsafeMutableBytes { ptr -> Bool in
            guard let ctx = CGContext(
                data: ptr.baseAddress,
                width: w,
                height: h,
                bitsPerComponent: 8,
                bytesPerRow: w * 4,
                space: cs,
                bitmapInfo: bitmapInfo
            ) else { return false }
            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        guard ok else { return nil }

        // Unpremultiply so chroma key operates cleanly in straight alpha space
        for i in stride(from: 0, to: bytes.count, by: 4) {
            let a = Int(bytes[i + 3])
            if a > 0 && a < 255 {
                bytes[i] = UInt8(min(255, (Int(bytes[i]) * 255) / a))
                bytes[i + 1] = UInt8(min(255, (Int(bytes[i + 1]) * 255) / a))
                bytes[i + 2] = UInt8(min(255, (Int(bytes[i + 2]) * 255) / a))
            }
        }
        return (bytes, w, h)
    }

    static func uiImage(fromRGBA bytes: [UInt8], width: Int, height: Int) -> UIImage? {
        guard width > 0, height > 0, bytes.count == width * height * 4,
              let cs = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
        let data = Data(bytes)
        guard let provider = CGDataProvider(data: data as CFData) else { return nil }
        let bitmapInfo = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.last.rawValue
        guard let cg = CGImage(
            width: width,
            height: height,
            bitsPerComponent: 8,
            bitsPerPixel: 32,
            bytesPerRow: width * 4,
            space: cs,
            bitmapInfo: CGBitmapInfo(rawValue: bitmapInfo),
            provider: provider,
            decode: nil,
            shouldInterpolate: true,
            intent: .defaultIntent
        ) else { return nil }
        return UIImage(cgImage: cg)
    }

    static func renderDesignToPNGData(_ design: SigilDesign, size: Int = 1024) -> Data? {
        let format = UIGraphicsImageRendererFormat()
        format.opaque = false
        format.scale = 1.0
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: size, height: size), format: format)
        let img = renderer.image { ctx in
            let cg = ctx.cgContext
            let sz = Double(size)
            let center = CGPoint(x: sz / 2.0, y: sz / 2.0)

            if design.dieCutBorderWidth > 0 || design.includeBackingDisc {
                let rad = sz * 0.44
                let rect = CGRect(x: center.x - rad, y: center.y - rad, width: rad * 2, height: rad * 2)
                cg.setFillColor(uiColor(hex: design.palette.backingHex).cgColor)
                cg.fillEllipse(in: rect)
                if design.dieCutBorderWidth > 0 {
                    cg.setStrokeColor(UIColor(red: 0xEC / 255.0, green: 0xEA / 255.0, blue: 0xE4 / 255.0, alpha: 1).cgColor)
                    cg.setLineWidth(design.dieCutBorderWidth * 2.0 * (sz / 512.0))
                    cg.strokeEllipse(in: rect)
                }
            }

            cg.setLineCap(.round)
            cg.setLineJoin(.round)
            let paths = SigilGeometryEngine.strokePaths(for: design, canvasSize: sz)
            for p in paths where !p.points.isEmpty {
                let hex = p.useAccentColor ? design.palette.accentHex : design.palette.primaryHex
                cg.setStrokeColor(uiColor(hex: hex).cgColor)
                cg.setLineWidth(p.lineWidth * (sz / 512.0))
                cg.beginPath()
                cg.move(to: CGPoint(x: p.points[0].x, y: p.points[0].y))
                for pt in p.points.dropFirst() {
                    cg.addLine(to: CGPoint(x: pt.x, y: pt.y))
                }
                if p.closed {
                    cg.closePath()
                }
                cg.strokePath()
            }
        }
        return img.pngData()
    }

    static func writeTemporaryPNG(_ data: Data, stem: String) -> URL? {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(stem)-\(UUID().uuidString.prefix(8)).png")
        do {
            try data.write(to: url, options: [.atomic])
            return url
        } catch {
            return nil
        }
    }

    private static func uiColor(hex: String) -> UIColor {
        let cleaned = hex.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
        var int: UInt64 = 0
        Scanner(string: cleaned).scanHexInt64(&int)
        return UIColor(
            red: CGFloat((int >> 16) & 0xFF) / 255.0,
            green: CGFloat((int >> 8) & 0xFF) / 255.0,
            blue: CGFloat(int & 0xFF) / 255.0,
            alpha: 1.0
        )
    }
}
#endif
