// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum SigilVaultKind: String, Codable, Sendable, CaseIterable {
    case vector
    case cutout
    case cloudAI
}

public struct SigilVaultItem: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public var title: String
    public var kind: SigilVaultKind
    public var design: SigilDesign?
    public var svgMarkup: String?
    public var subjectFraction: Double?
    public var remoteURL: String?
    public var isFavorite: Bool
    public let createdISO8601: String

    public init(
        id: String = UUID().uuidString,
        title: String,
        kind: SigilVaultKind,
        design: SigilDesign? = nil,
        svgMarkup: String? = nil,
        subjectFraction: Double? = nil,
        remoteURL: String? = nil,
        isFavorite: Bool = false,
        createdISO8601: String = ISO8601DateFormatter().string(from: Date())
    ) {
        self.id = id
        self.title = title
        self.kind = kind
        self.design = design
        self.svgMarkup = svgMarkup
        self.subjectFraction = subjectFraction
        self.remoteURL = remoteURL
        self.isFavorite = isFavorite
        self.createdISO8601 = createdISO8601
    }
}

public final class SigilVaultStore {
    public let directoryURL: URL
    private let indexURL: URL
    private let fm: FileManager

    public init(directoryURL: URL? = nil, fileManager: FileManager = .default) {
        self.fm = fileManager
        let resolved: URL
        if let directoryURL {
            resolved = directoryURL
        } else {
            let base = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? fileManager.temporaryDirectory
            resolved = base.appendingPathComponent("SigilCraftVault", isDirectory: true)
        }
        self.directoryURL = resolved
        self.indexURL = resolved.appendingPathComponent("vault_index.json", isDirectory: false)
    }

    public func loadAll() -> [SigilVaultItem] {
        guard fm.fileExists(atPath: indexURL.path),
              let data = try? Data(contentsOf: indexURL),
              let items = try? JSONDecoder().decode([SigilVaultItem].self, from: data) else {
            return []
        }
        return items
    }

    public func saveAll(_ items: [SigilVaultItem]) throws {
        try fm.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(items)
        try data.write(to: indexURL, options: [.atomic])
    }

    @discardableResult
    public func appendVectorSigil(_ design: SigilDesign) throws -> SigilVaultItem {
        var items = loadAll()
        let svg = SigilGeometryEngine.exportSVG(for: design)
        let item = SigilVaultItem(
            title: design.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? design.shape.displayName : design.title,
            kind: .vector,
            design: design,
            svgMarkup: svg
        )
        items.insert(item, at: 0)
        try saveAll(items)
        return item
    }

    @discardableResult
    public func appendCutoutSigil(title: String, matte: SigilMatteResult) throws -> SigilVaultItem {
        var items = loadAll()
        let item = SigilVaultItem(
            title: title,
            kind: .cutout,
            subjectFraction: matte.subjectFraction
        )
        let binURL = assetDataURL(for: item.id, ext: "rgba")
        try fm.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        var header = Data("RGBA".utf8)
        var w = UInt32(matte.width).bigEndian
        var h = UInt32(matte.height).bigEndian
        header.append(Data(bytes: &w, count: 4))
        header.append(Data(bytes: &h, count: 4))
        header.append(contentsOf: matte.rgbaBytes)
        try header.write(to: binURL, options: [.atomic])

        items.insert(item, at: 0)
        try saveAll(items)
        return item
    }

    public func toggleFavorite(id: String) throws -> [SigilVaultItem] {
        var items = loadAll()
        if let idx = items.firstIndex(where: { $0.id == id }) {
            items[idx].isFavorite.toggle()
            try saveAll(items)
        }
        return items
    }

    public func delete(id: String) throws -> [SigilVaultItem] {
        var items = loadAll()
        items.removeAll { $0.id == id }
        try saveAll(items)
        let binURL = assetDataURL(for: id, ext: "rgba")
        if fm.fileExists(atPath: binURL.path) {
            try? fm.removeItem(at: binURL)
        }
        return items
    }

    public func assetDataURL(for id: String, ext: String) -> URL {
        directoryURL.appendingPathComponent("\(id).\(ext)", isDirectory: false)
    }

    public static func seededStarterItems() -> [SigilVaultItem] {
        let presets: [SigilDesign] = [
            SigilDesign(title: "Symon Orbital", shape: .orbitalHex, palette: .symonEmerald, sides: 6, rings: 2),
            SigilDesign(title: "North Star Badge", shape: .starCompass, palette: .brassAmber, sides: 8, rings: 2),
            SigilDesign(title: "Sentinel Shield", shape: .shieldMark, palette: .frostSlate, sides: 5, rings: 2),
        ]
        return presets.map {
            SigilVaultItem(title: $0.title, kind: .vector, design: $0, svgMarkup: SigilGeometryEngine.exportSVG(for: $0))
        }
    }
}
