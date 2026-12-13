// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import FieldSnapCore

#if canImport(UIKit)
import UIKit
import CoreGraphics

enum FieldImageBridge {
    static func normalizedImage(from data: Data) -> UIImage? {
        guard let image = UIImage(data: data) else { return nil }
        if image.imageOrientation == .up {
            return image
        }
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1.0
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: image.size, format: format)
        return renderer.image { _ in
            image.draw(in: CGRect(origin: .zero, size: image.size))
        }
    }

    static func cropImage(_ image: UIImage, pixelRect: PixelRect) -> UIImage? {
        guard let cg = image.cgImage else { return nil }
        let rect = CGRect(x: pixelRect.x, y: pixelRect.y, width: pixelRect.width, height: pixelRect.height)
        guard let cropped = cg.cropping(to: rect) else { return nil }
        return UIImage(cgImage: cropped, scale: 1.0, orientation: .up)
    }

    static func jpegData(from image: UIImage, quality: CGFloat = 0.92) -> Data? {
        image.jpegData(compressionQuality: quality)
    }

    static func writeTemporaryFile(_ data: Data, filename: String) -> URL? {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(filename)
        do {
            try data.write(to: url, options: [.atomic])
            return url
        } catch {
            return nil
        }
    }

    static func saveToPhotoLibrary(_ data: Data) -> Bool {
        guard let image = UIImage(data: data) else { return false }
        UIImageWriteToSavedPhotosAlbum(image, nil, nil, nil)
        return true
    }
}
#endif
#endif
