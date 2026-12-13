// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum ExifScrubberError: Error, LocalizedError, Sendable, Equatable {
    case invalidJPEG
    case truncatedSegment

    public var errorDescription: String? {
        switch self {
        case .invalidJPEG:
            return "Input data is not a valid JPEG image (missing SOI 0xFFD8 marker)."
        case .truncatedSegment:
            return "JPEG metadata segment is truncated or malformed."
        }
    }
}

public enum ExifPrivacyRisk: String, Codable, Sendable, Equatable {
    case clean
    case moderate
    case high

    public var label: String {
        switch self {
        case .clean: return "Clean"
        case .moderate: return "Device / Time Tags"
        case .high: return "GPS Location Exposed"
        }
    }
}

public struct GPSCoordinates: Codable, Sendable, Equatable {
    public let latitude: Double
    public let longitude: Double
    public let altitudeMeters: Double?

    public init(latitude: Double, longitude: Double, altitudeMeters: Double? = nil) {
        self.latitude = latitude
        self.longitude = longitude
        self.altitudeMeters = altitudeMeters
    }

    public var formattedString: String {
        let latDir = latitude >= 0 ? "N" : "S"
        let lonDir = longitude >= 0 ? "E" : "W"
        let base = String(format: "%.5f° %@, %.5f° %@", abs(latitude), latDir, abs(longitude), lonDir)
        if let alt = altitudeMeters {
            return "\(base) (\(String(format: "%.1f", alt)) m)"
        }
        return base
    }
}

public struct ExifTagItem: Identifiable, Codable, Sendable, Equatable {
    public let id: String
    public let group: String
    public let name: String
    public let value: String
    public let isSensitive: Bool

    public init(group: String, name: String, value: String, isSensitive: Bool) {
        self.id = "\(group):\(name):\(value)"
        self.group = group
        self.name = name
        self.value = value
        self.isSensitive = isSensitive
    }
}

public struct ExifInspectionReport: Codable, Sendable, Equatable {
    public let isValidJPEG: Bool
    public let fileSizeBytes: Int
    public let hasEXIF: Bool
    public let hasGPS: Bool
    public let hasXMP: Bool
    public let hasIPTC: Bool
    public let hasICCProfile: Bool
    public let hasComments: Bool
    public let cameraMake: String?
    public let cameraModel: String?
    public let software: String?
    public let dateTimeOriginal: String?
    public let orientation: Int?
    public let gps: GPSCoordinates?
    public let tags: [ExifTagItem]
    public let risk: ExifPrivacyRisk

    public var summary: String {
        if !isValidJPEG {
            return "Not a JPEG stream"
        }
        switch risk {
        case .high:
            return "GPS coordinates and identifying EXIF metadata detected."
        case .moderate:
            return "Camera, software, or timestamp metadata detected (no GPS)."
        case .clean:
            return "No GPS, EXIF, XMP, IPTC, or comment metadata detected."
        }
    }
}

public struct ScrubOptions: Codable, Sendable, Equatable {
    public var stripEXIF: Bool
    public var stripXMP: Bool
    public var stripIPTC: Bool
    public var stripComments: Bool
    public var preserveColorProfile: Bool

    public init(
        stripEXIF: Bool = true,
        stripXMP: Bool = true,
        stripIPTC: Bool = true,
        stripComments: Bool = true,
        preserveColorProfile: Bool = true
    ) {
        self.stripEXIF = stripEXIF
        self.stripXMP = stripXMP
        self.stripIPTC = stripIPTC
        self.stripComments = stripComments
        self.preserveColorProfile = preserveColorProfile
    }
}

public struct ScrubResult: Sendable, Equatable {
    public let scrubbedData: Data
    public let originalBytes: Int
    public let scrubbedBytes: Int
    public let bytesRemoved: Int
    public let removedSegments: [String]
    public let preservedSegments: [String]
    public let beforeReport: ExifInspectionReport
    public let afterReport: ExifInspectionReport
}

/// Pure-Foundation binary JPEG/EXIF/GPS/XMP/IPTC inspector and lossless segment scrubber.
public enum ExifScrubberEngine {
    private static let exifHeader: [UInt8] = [0x45, 0x78, 0x69, 0x66, 0x00, 0x00] // "Exif\0\0"
    private static let xmpPrefix = Data("http://ns.adobe.com/xap/1.0/\0".utf8)
    private static let iccPrefix = Data("ICC_PROFILE\0".utf8)

    public static func inspect(jpegData data: Data) -> ExifInspectionReport {
        let bytes = [UInt8](data)
        guard bytes.count >= 4, bytes[0] == 0xFF, bytes[1] == 0xD8 else {
            return ExifInspectionReport(
                isValidJPEG: false,
                fileSizeBytes: data.count,
                hasEXIF: false,
                hasGPS: false,
                hasXMP: false,
                hasIPTC: false,
                hasICCProfile: false,
                hasComments: false,
                cameraMake: nil,
                cameraModel: nil,
                software: nil,
                dateTimeOriginal: nil,
                orientation: nil,
                gps: nil,
                tags: [],
                risk: .clean
            )
        }

        var hasEXIF = false
        var hasXMP = false
        var hasIPTC = false
        var hasICC = false
        var hasComments = false
        var cameraMake: String?
        var cameraModel: String?
        var software: String?
        var dateTimeOriginal: String?
        var orientation: Int?
        var gps: GPSCoordinates?
        var tags: [ExifTagItem] = []

        var offset = 2
        while offset + 1 < bytes.count {
            if bytes[offset] != 0xFF {
                break
            }
            while offset < bytes.count && bytes[offset] == 0xFF {
                offset += 1
            }
            guard offset < bytes.count else { break }
            let marker = bytes[offset]
            offset += 1

            // EOI or SOS (entropy-coded image data begins at SOS)
            if marker == 0xD9 || marker == 0xDA {
                break
            }
            // Standalone markers without length
            if marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7) {
                continue
            }
            guard offset + 1 < bytes.count else { break }
            let segLen = (Int(bytes[offset]) << 8) | Int(bytes[offset + 1])
            guard segLen >= 2, offset + segLen <= bytes.count else { break }
            let payloadStart = offset + 2
            let payloadEnd = offset + segLen
            let payload = Array(bytes[payloadStart..<payloadEnd])

            switch marker {
            case 0xE1: // APP1 (EXIF or XMP)
                if payload.count >= 6 && Array(payload[0..<6]) == exifHeader {
                    hasEXIF = true
                    let tiff = Array(payload[6...])
                    let parsed = parseTIFF(tiff)
                    cameraMake = cameraMake ?? parsed.make
                    cameraModel = cameraModel ?? parsed.model
                    software = software ?? parsed.software
                    dateTimeOriginal = dateTimeOriginal ?? parsed.dateTimeOriginal
                    orientation = orientation ?? parsed.orientation
                    gps = gps ?? parsed.gps
                    tags.append(contentsOf: parsed.tags)
                } else if payload.count >= xmpPrefix.count && Data(payload[0..<xmpPrefix.count]) == xmpPrefix {
                    hasXMP = true
                    tags.append(ExifTagItem(group: "XMP", name: "Adobe XMP Packet", value: "\(payload.count) bytes", isSensitive: true))
                }
            case 0xE2: // APP2 (ICC Profile)
                if payload.count >= iccPrefix.count && Data(payload[0..<iccPrefix.count]) == iccPrefix {
                    hasICC = true
                    tags.append(ExifTagItem(group: "Color", name: "ICC Color Profile", value: "\(payload.count) bytes", isSensitive: false))
                }
            case 0xED: // APP13 (IPTC / Photoshop)
                hasIPTC = true
                tags.append(ExifTagItem(group: "IPTC", name: "IPTC / Photoshop Block", value: "\(payload.count) bytes", isSensitive: true))
            case 0xFE: // COM (JPEG Comment)
                hasComments = true
                let commentText = String(bytes: payload, encoding: .utf8)?
                    .trimmingCharacters(in: .whitespacesAndNewlines) ?? "\(payload.count) bytes"
                tags.append(ExifTagItem(group: "Comment", name: "JPEG Comment", value: commentText, isSensitive: true))
            default:
                break
            }

            offset = payloadEnd
        }

        let hasGPS = gps != nil
        let risk: ExifPrivacyRisk
        if hasGPS {
            risk = .high
        } else if hasEXIF || hasXMP || hasIPTC || hasComments {
            risk = .moderate
        } else {
            risk = .clean
        }

        return ExifInspectionReport(
            isValidJPEG: true,
            fileSizeBytes: data.count,
            hasEXIF: hasEXIF,
            hasGPS: hasGPS,
            hasXMP: hasXMP,
            hasIPTC: hasIPTC,
            hasICCProfile: hasICC,
            hasComments: hasComments,
            cameraMake: cameraMake,
            cameraModel: cameraModel,
            software: software,
            dateTimeOriginal: dateTimeOriginal,
            orientation: orientation,
            gps: gps,
            tags: tags,
            risk: risk
        )
    }

    public static func scrub(jpegData data: Data, options: ScrubOptions = ScrubOptions()) throws -> ScrubResult {
        let bytes = [UInt8](data)
        guard bytes.count >= 4, bytes[0] == 0xFF, bytes[1] == 0xD8 else {
            throw ExifScrubberError.invalidJPEG
        }

        let beforeReport = inspect(jpegData: data)
        var out = Data([0xFF, 0xD8])
        var removed: [String] = []
        var preserved: [String] = []

        var offset = 2
        while offset < bytes.count {
            guard bytes[offset] == 0xFF else {
                // Unexpected trailing bytes outside segment framing; copy verbatim
                out.append(contentsOf: bytes[offset...])
                break
            }
            let markerStart = offset
            while offset < bytes.count && bytes[offset] == 0xFF {
                offset += 1
            }
            guard offset < bytes.count else { break }
            let marker = bytes[offset]
            offset += 1

            // SOS: copy SOS header and all remaining scan data + EOI verbatim
            if marker == 0xDA {
                out.append(contentsOf: bytes[markerStart...])
                break
            }
            // EOI
            if marker == 0xD9 {
                out.append(contentsOf: bytes[markerStart..<offset])
                break
            }
            // Standalone markers
            if marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7) {
                out.append(contentsOf: bytes[markerStart..<offset])
                continue
            }

            guard offset + 1 < bytes.count else {
                throw ExifScrubberError.truncatedSegment
            }
            let segLen = (Int(bytes[offset]) << 8) | Int(bytes[offset + 1])
            guard segLen >= 2, offset + segLen <= bytes.count else {
                throw ExifScrubberError.truncatedSegment
            }
            let payloadStart = offset + 2
            let segmentEnd = offset + segLen
            let payload = Array(bytes[payloadStart..<segmentEnd])

            var shouldDrop = false
            var label = String(format: "0xFF%02X", marker)

            switch marker {
            case 0xE1:
                if payload.count >= 6 && Array(payload[0..<6]) == exifHeader {
                    label = "APP1 (EXIF/GPS)"
                    shouldDrop = options.stripEXIF
                } else if payload.count >= xmpPrefix.count && Data(payload[0..<xmpPrefix.count]) == xmpPrefix {
                    label = "APP1 (XMP)"
                    shouldDrop = options.stripXMP
                } else {
                    label = "APP1"
                    shouldDrop = options.stripEXIF
                }
            case 0xE2:
                if payload.count >= iccPrefix.count && Data(payload[0..<iccPrefix.count]) == iccPrefix {
                    label = "APP2 (ICC Profile)"
                    shouldDrop = !options.preserveColorProfile
                }
            case 0xED:
                label = "APP13 (IPTC)"
                shouldDrop = options.stripIPTC
            case 0xFE:
                label = "COM (Comment)"
                shouldDrop = options.stripComments
            default:
                shouldDrop = false
            }

            if shouldDrop {
                removed.append(label)
            } else {
                out.append(contentsOf: bytes[markerStart..<segmentEnd])
                if marker == 0xE0 {
                    preserved.append("APP0 (JFIF)")
                } else if marker == 0xE2 {
                    preserved.append(label)
                }
            }

            offset = segmentEnd
        }

        let afterReport = inspect(jpegData: out)
        return ScrubResult(
            scrubbedData: out,
            originalBytes: data.count,
            scrubbedBytes: out.count,
            bytesRemoved: max(0, data.count - out.count),
            removedSegments: removed,
            preservedSegments: preserved,
            beforeReport: beforeReport,
            afterReport: afterReport
        )
    }

    /// Generates a structurally valid 1x1 JPEG containing realistic EXIF, GPS, XMP, ICC, and Comment segments
    /// for offline unit testing and App Review verification without requiring photo library permissions.
    public static func syntheticSampleJPEG(
        includeGPS: Bool = true,
        includeXMP: Bool = true,
        includeICC: Bool = true
    ) -> Data {
        var jpeg = Data([0xFF, 0xD8])

        // APP0 JFIF
        let jfifPayload: [UInt8] = [
            0x4A, 0x46, 0x49, 0x46, 0x00, // "JFIF\0"
            0x01, 0x01,                   // v1.1
            0x01,                         // DPI
            0x00, 0x48, 0x00, 0x48,       // 72x72
            0x00, 0x00
        ]
        appendSegment(to: &jpeg, marker: 0xE0, payload: jfifPayload)

        // APP1 EXIF (Big-endian TIFF "MM")
        let tiffBytes = buildSampleTIFF(includeGPS: includeGPS)
        var exifPayload = exifHeader
        exifPayload.append(contentsOf: tiffBytes)
        appendSegment(to: &jpeg, marker: 0xE1, payload: exifPayload)

        // APP1 XMP
        if includeXMP {
            var xmp = [UInt8](xmpPrefix)
            let xml = "<x:xmpmeta><rdf:RDF><rdf:Description xmp:CreatorTool=\"FieldSnap Sample\"/></rdf:RDF></x:xmpmeta>"
            xmp.append(contentsOf: xml.utf8)
            appendSegment(to: &jpeg, marker: 0xE1, payload: xmp)
        }

        // APP2 ICC Profile
        if includeICC {
            var icc = [UInt8](iccPrefix)
            icc.append(contentsOf: [0x01, 0x01, 0x00, 0x00, 0x73, 0x52, 0x47, 0x42])
            appendSegment(to: &jpeg, marker: 0xE2, payload: icc)
        }

        // COM Comment
        let comment = Array("FieldSnap calibration photo — contains sample GPS".utf8)
        appendSegment(to: &jpeg, marker: 0xFE, payload: comment)

        // Minimal valid 1x1 grayscale JPEG body (DQT, SOF0, DHT, SOS, entropy byte, EOI)
        let dqt: [UInt8] = [0x00] + [UInt8](repeating: 0x10, count: 64)
        appendSegment(to: &jpeg, marker: 0xDB, payload: dqt)

        let sof0: [UInt8] = [
            0x08,       // 8-bit precision
            0x00, 0x01, // height = 1
            0x00, 0x01, // width = 1
            0x01,       // 1 component
            0x01, 0x11, 0x00
        ]
        appendSegment(to: &jpeg, marker: 0xC0, payload: sof0)

        let dhtDC: [UInt8] = [
            0x00,
            0x00, 0x01, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01,
            0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
            0x08, 0x09, 0x0A, 0x0B
        ]
        appendSegment(to: &jpeg, marker: 0xC4, payload: dhtDC)

        let sos: [UInt8] = [0x01, 0x01, 0x00, 0x00, 0x3F, 0x00]
        appendSegment(to: &jpeg, marker: 0xDA, payload: sos)
        jpeg.append(contentsOf: [0x7F, 0xFF, 0xD9])

        return jpeg
    }

    // MARK: - Private TIFF/EXIF Helpers

    private struct ParsedTIFF {
        var make: String?
        var model: String?
        var software: String?
        var dateTimeOriginal: String?
        var orientation: Int?
        var gps: GPSCoordinates?
        var tags: [ExifTagItem] = []
    }

    private static func parseTIFF(_ bytes: [UInt8]) -> ParsedTIFF {
        var result = ParsedTIFF()
        guard bytes.count >= 8 else { return result }

        let littleEndian: Bool
        if bytes[0] == 0x49 && bytes[1] == 0x49 {
            littleEndian = true
        } else if bytes[0] == 0x4D && bytes[1] == 0x4D {
            littleEndian = false
        } else {
            return result
        }

        let magic = readUInt16(bytes, at: 2, littleEndian: littleEndian)
        guard magic == 42 else { return result }

        let ifd0Offset = Int(readUInt32(bytes, at: 4, littleEndian: littleEndian))
        var exifIFDOffset: Int?
        var gpsIFDOffset: Int?

        for entry in readIFDEntries(bytes, at: ifd0Offset, littleEndian: littleEndian) {
            switch entry.tag {
            case 0x010F: // Make
                if let str = readASCII(bytes, entry: entry) {
                    result.make = str
                    result.tags.append(ExifTagItem(group: "IFD0", name: "Camera Make", value: str, isSensitive: true))
                }
            case 0x0110: // Model
                if let str = readASCII(bytes, entry: entry) {
                    result.model = str
                    result.tags.append(ExifTagItem(group: "IFD0", name: "Camera Model", value: str, isSensitive: true))
                }
            case 0x0112: // Orientation
                if let val = readShortOrLong(bytes, entry: entry, littleEndian: littleEndian) {
                    result.orientation = val
                    result.tags.append(ExifTagItem(group: "IFD0", name: "Orientation", value: "\(val)", isSensitive: false))
                }
            case 0x0131: // Software
                if let str = readASCII(bytes, entry: entry) {
                    result.software = str
                    result.tags.append(ExifTagItem(group: "IFD0", name: "Software", value: str, isSensitive: true))
                }
            case 0x0132: // DateTime
                if let str = readASCII(bytes, entry: entry) {
                    result.dateTimeOriginal = result.dateTimeOriginal ?? str
                    result.tags.append(ExifTagItem(group: "IFD0", name: "DateTime", value: str, isSensitive: true))
                }
            case 0x8769: // ExifIFDPointer
                exifIFDOffset = readShortOrLong(bytes, entry: entry, littleEndian: littleEndian)
            case 0x8825: // GPSInfoIFDPointer
                gpsIFDOffset = readShortOrLong(bytes, entry: entry, littleEndian: littleEndian)
            default:
                break
            }
        }

        if let exifOff = exifIFDOffset {
            for entry in readIFDEntries(bytes, at: exifOff, littleEndian: littleEndian) {
                switch entry.tag {
                case 0x9003: // DateTimeOriginal
                    if let str = readASCII(bytes, entry: entry) {
                        result.dateTimeOriginal = str
                        result.tags.append(ExifTagItem(group: "Exif", name: "DateTimeOriginal", value: str, isSensitive: true))
                    }
                case 0xA434: // LensModel
                    if let str = readASCII(bytes, entry: entry) {
                        result.tags.append(ExifTagItem(group: "Exif", name: "Lens Model", value: str, isSensitive: true))
                    }
                default:
                    break
                }
            }
        }

        if let gpsOff = gpsIFDOffset {
            var latRef = "N"
            var lonRef = "E"
            var latDMS: [Double]?
            var lonDMS: [Double]?
            var altRef = 0
            var altVal: Double?

            for entry in readIFDEntries(bytes, at: gpsOff, littleEndian: littleEndian) {
                switch entry.tag {
                case 0x0001:
                    latRef = readASCII(bytes, entry: entry) ?? "N"
                case 0x0002:
                    latDMS = readRationals(bytes, entry: entry, littleEndian: littleEndian)
                case 0x0003:
                    lonRef = readASCII(bytes, entry: entry) ?? "E"
                case 0x0004:
                    lonDMS = readRationals(bytes, entry: entry, littleEndian: littleEndian)
                case 0x0005:
                    if entry.count >= 1 {
                        altRef = Int(entry.rawValueBytes[0])
                    }
                case 0x0006:
                    altVal = readRationals(bytes, entry: entry, littleEndian: littleEndian)?.first
                default:
                    break
                }
            }

            if let lat = latDMS, lat.count == 3, let lon = lonDMS, lon.count == 3 {
                var latDec = lat[0] + lat[1] / 60.0 + lat[2] / 3600.0
                if latRef.uppercased().hasPrefix("S") { latDec = -latDec }
                var lonDec = lon[0] + lon[1] / 60.0 + lon[2] / 3600.0
                if lonRef.uppercased().hasPrefix("W") { lonDec = -lonDec }
                let signedAlt = altVal.map { altRef == 1 ? -$0 : $0 }
                let coords = GPSCoordinates(latitude: latDec, longitude: lonDec, altitudeMeters: signedAlt)
                result.gps = coords
                result.tags.append(ExifTagItem(group: "GPS", name: "Coordinates", value: coords.formattedString, isSensitive: true))
            }
        }

        return result
    }

    private struct IFDEntry {
        let tag: UInt16
        let type: UInt16
        let count: UInt32
        let valueOrOffset: UInt32
        let rawValueBytes: [UInt8]
    }

    private static func readIFDEntries(_ bytes: [UInt8], at offset: Int, littleEndian: Bool) -> [IFDEntry] {
        guard offset >= 0, offset + 2 <= bytes.count else { return [] }
        let count = Int(readUInt16(bytes, at: offset, littleEndian: littleEndian))
        var entries: [IFDEntry] = []
        var cursor = offset + 2
        for _ in 0..<count {
            guard cursor + 12 <= bytes.count else { break }
            let tag = readUInt16(bytes, at: cursor, littleEndian: littleEndian)
            let type = readUInt16(bytes, at: cursor + 2, littleEndian: littleEndian)
            let valCount = readUInt32(bytes, at: cursor + 4, littleEndian: littleEndian)
            let valOrOff = readUInt32(bytes, at: cursor + 8, littleEndian: littleEndian)
            let raw = Array(bytes[(cursor + 8)..<(cursor + 12)])
            entries.append(IFDEntry(tag: tag, type: type, count: valCount, valueOrOffset: valOrOff, rawValueBytes: raw))
            cursor += 12
        }
        return entries
    }

    private static func readASCII(_ bytes: [UInt8], entry: IFDEntry) -> String? {
        guard entry.type == 2, entry.count > 0 else { return nil }
        let slice: [UInt8]
        if entry.count <= 4 {
            slice = Array(entry.rawValueBytes.prefix(Int(entry.count)))
        } else {
            let start = Int(entry.valueOrOffset)
            let end = start + Int(entry.count)
            guard start >= 0, end <= bytes.count else { return nil }
            slice = Array(bytes[start..<end])
        }
        let trimmed = slice.prefix { $0 != 0 }
        return String(bytes: trimmed, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func readShortOrLong(_ bytes: [UInt8], entry: IFDEntry, littleEndian: Bool) -> Int? {
        if entry.type == 3 {
            let val = readUInt16(entry.rawValueBytes, at: 0, littleEndian: littleEndian)
            return Int(val)
        } else if entry.type == 4 {
            return Int(entry.valueOrOffset)
        }
        return nil
    }

    private static func readRationals(_ bytes: [UInt8], entry: IFDEntry, littleEndian: Bool) -> [Double]? {
        guard entry.type == 5, entry.count > 0 else { return nil }
        let start = Int(entry.valueOrOffset)
        let totalBytes = Int(entry.count) * 8
        guard start >= 0, start + totalBytes <= bytes.count else { return nil }
        var out: [Double] = []
        for i in 0..<Int(entry.count) {
            let num = Double(readUInt32(bytes, at: start + i * 8, littleEndian: littleEndian))
            let den = Double(readUInt32(bytes, at: start + i * 8 + 4, littleEndian: littleEndian))
            out.append(den == 0 ? 0 : num / den)
        }
        return out
    }

    private static func readUInt16(_ bytes: [UInt8], at offset: Int, littleEndian: Bool) -> UInt16 {
        if littleEndian {
            return UInt16(bytes[offset]) | (UInt16(bytes[offset + 1]) << 8)
        } else {
            return (UInt16(bytes[offset]) << 8) | UInt16(bytes[offset + 1])
        }
    }

    private static func readUInt32(_ bytes: [UInt8], at offset: Int, littleEndian: Bool) -> UInt32 {
        if littleEndian {
            return UInt32(bytes[offset])
                | (UInt32(bytes[offset + 1]) << 8)
                | (UInt32(bytes[offset + 2]) << 16)
                | (UInt32(bytes[offset + 3]) << 24)
        } else {
            return (UInt32(bytes[offset]) << 24)
                | (UInt32(bytes[offset + 1]) << 16)
                | (UInt32(bytes[offset + 2]) << 8)
                | UInt32(bytes[offset + 3])
        }
    }

    private static func appendSegment(to data: inout Data, marker: UInt8, payload: [UInt8]) {
        let len = payload.count + 2
        data.append(0xFF)
        data.append(marker)
        data.append(UInt8((len >> 8) & 0xFF))
        data.append(UInt8(len & 0xFF))
        data.append(contentsOf: payload)
    }

    private static func buildSampleTIFF(includeGPS: Bool) -> [UInt8] {
        // Big-endian TIFF ("MM")
        var buf: [UInt8] = [0x4D, 0x4D, 0x00, 0x2A, 0x00, 0x00, 0x00, 0x08]

        func appendU16(_ v: UInt16, to arr: inout [UInt8]) {
            arr.append(UInt8((v >> 8) & 0xFF))
            arr.append(UInt8(v & 0xFF))
        }
        func appendU32(_ v: UInt32, to arr: inout [UInt8]) {
            arr.append(UInt8((v >> 24) & 0xFF))
            arr.append(UInt8((v >> 16) & 0xFF))
            arr.append(UInt8((v >> 8) & 0xFF))
            arr.append(UInt8(v & 0xFF))
        }

        let makeStr = Array("Apple\0".utf8)
        let modelStr = Array("iPhone 16 Pro\0".utf8)
        let softStr = Array("iOS 18.2\0".utf8)
        let dtStr = Array("2026:10:14 14:22:10\0".utf8)

        let ifd0EntryCount = includeGPS ? 6 : 5
        let ifd0Size = 2 + ifd0EntryCount * 12 + 4
        var dataCursor = 8 + ifd0Size

        let makeOff = UInt32(dataCursor); dataCursor += makeStr.count
        let modelOff = UInt32(dataCursor); dataCursor += modelStr.count
        let softOff = UInt32(dataCursor); dataCursor += softStr.count
        let dtOff = UInt32(dataCursor); dataCursor += dtStr.count

        // GPS IFD placed right after IFD0 strings
        let gpsIFDOffset = UInt32(dataCursor)

        // Write IFD0
        appendU16(UInt16(ifd0EntryCount), to: &buf)
        // 0x010F Make
        appendU16(0x010F, to: &buf); appendU16(2, to: &buf); appendU32(UInt32(makeStr.count), to: &buf); appendU32(makeOff, to: &buf)
        // 0x0110 Model
        appendU16(0x0110, to: &buf); appendU16(2, to: &buf); appendU32(UInt32(modelStr.count), to: &buf); appendU32(modelOff, to: &buf)
        // 0x0112 Orientation = 1
        appendU16(0x0112, to: &buf); appendU16(3, to: &buf); appendU32(1, to: &buf); appendU16(1, to: &buf); appendU16(0, to: &buf)
        // 0x0131 Software
        appendU16(0x0131, to: &buf); appendU16(2, to: &buf); appendU32(UInt32(softStr.count), to: &buf); appendU32(softOff, to: &buf)
        // 0x0132 DateTime
        appendU16(0x0132, to: &buf); appendU16(2, to: &buf); appendU32(UInt32(dtStr.count), to: &buf); appendU32(dtOff, to: &buf)
        // 0x8825 GPSInfoIFDPointer
        if includeGPS {
            appendU16(0x8825, to: &buf); appendU16(4, to: &buf); appendU32(1, to: &buf); appendU32(gpsIFDOffset, to: &buf)
        }
        // Next IFD = 0
        appendU32(0, to: &buf)

        // Write IFD0 string payloads
        buf.append(contentsOf: makeStr)
        buf.append(contentsOf: modelStr)
        buf.append(contentsOf: softStr)
        buf.append(contentsOf: dtStr)

        if includeGPS {
            // GPS IFD: 6 entries (LatRef, Lat, LonRef, Lon, AltRef, Alt)
            let gpsEntries = 6
            let gpsIFDSize = 2 + gpsEntries * 12 + 4
            let latDataOff = UInt32(buf.count + gpsIFDSize)
            let lonDataOff = latDataOff + 24
            let altDataOff = lonDataOff + 24

            appendU16(UInt16(gpsEntries), to: &buf)
            // 0x0001 GPSLatitudeRef = "N\0"
            appendU16(0x0001, to: &buf); appendU16(2, to: &buf); appendU32(2, to: &buf); buf.append(contentsOf: [0x4E, 0x00, 0x00, 0x00])
            // 0x0002 GPSLatitude = 37° 46' 29.64" (37.7749° N)
            appendU16(0x0002, to: &buf); appendU16(5, to: &buf); appendU32(3, to: &buf); appendU32(latDataOff, to: &buf)
            // 0x0003 GPSLongitudeRef = "W\0"
            appendU16(0x0003, to: &buf); appendU16(2, to: &buf); appendU32(2, to: &buf); buf.append(contentsOf: [0x57, 0x00, 0x00, 0x00])
            // 0x0004 GPSLongitude = 122° 25' 9.84" (122.4194° W)
            appendU16(0x0004, to: &buf); appendU16(5, to: &buf); appendU32(3, to: &buf); appendU32(lonDataOff, to: &buf)
            // 0x0005 GPSAltitudeRef = 0 (above sea level)
            appendU16(0x0005, to: &buf); appendU16(1, to: &buf); appendU32(1, to: &buf); buf.append(contentsOf: [0x00, 0x00, 0x00, 0x00])
            // 0x0006 GPSAltitude = 16.0 m
            appendU16(0x0006, to: &buf); appendU16(5, to: &buf); appendU32(1, to: &buf); appendU32(altDataOff, to: &buf)
            appendU32(0, to: &buf)

            // Lat rationals: 37/1, 46/1, 2964/100
            appendU32(37, to: &buf); appendU32(1, to: &buf)
            appendU32(46, to: &buf); appendU32(1, to: &buf)
            appendU32(2964, to: &buf); appendU32(100, to: &buf)
            // Lon rationals: 122/1, 25/1, 984/100
            appendU32(122, to: &buf); appendU32(1, to: &buf)
            appendU32(25, to: &buf); appendU32(1, to: &buf)
            appendU32(984, to: &buf); appendU32(100, to: &buf)
            // Alt rational: 160/10
            appendU32(160, to: &buf); appendU32(10, to: &buf)
        }

        return buf
    }
}
