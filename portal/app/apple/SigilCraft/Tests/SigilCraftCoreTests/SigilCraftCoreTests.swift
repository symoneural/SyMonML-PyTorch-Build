// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import XCTest
@testable import SigilCraftCore

final class SigilCraftCoreTests: XCTestCase {
    func testGeometrySVGGenerationContainsPathsAndSafeTitle() {
        let design = SigilDesign(
            title: "Alpha <Test> Badge",
            shape: .orbitalHex,
            palette: .symonEmerald,
            sides: 6,
            rings: 2,
            rotationDegrees: 15,
            strokeWidth: 12,
            dieCutBorderWidth: 10
        )
        let paths = SigilGeometryEngine.strokePaths(for: design)
        XCTAssertEqual(paths.count, 2)
        XCTAssertEqual(paths[0].points.count, 6)

        let svg = SigilGeometryEngine.exportSVG(for: design, size: 512)
        XCTAssertTrue(svg.contains("<svg xmlns=\"http://www.w3.org/2000/svg\""))
        XCTAssertTrue(svg.contains("<title>Alpha &lt;Test&gt; Badge</title>"))
        XCTAssertTrue(svg.contains("#2DBE60"))
        XCTAssertTrue(svg.contains("<path d=\"M"))
    }

    func testMatteEngineKeysBorderAndPreservesInteriorHole() {
        let sprite = SigilMatteEngine.makeCalibrationSpriteRGBA(size: 96)
        let res = SigilMatteEngine.process(
            rgba: sprite.rgba,
            width: sprite.width,
            height: sprite.height,
            options: SigilMatteOptions(
                keyMode: .autoCorners,
                tolerance: 70,
                featherRadius: 1,
                despillStrength: 0.85,
                dieCutBorderPixels: 0
            )
        )
        XCTAssertFalse(res.isDegenerate)
        XCTAssertEqual(res.sampledKeyColor, SigilRGB(r: 0, g: 255, b: 0))

        // Corner (0,0) must be transparent
        XCTAssertEqual(res.rgbaBytes[3], 0)

        // Exact center (48,48) has enclosed green hue but is NOT connected to border: must stay opaque!
        let centerIdx = (48 * 96 + 48) * 4
        XCTAssertEqual(res.rgbaBytes[centerIdx + 3], 255)

        // Outer amber ring pixel (e.g. radius 22 from center -> (70, 48)) must stay opaque
        let ringIdx = (48 * 96 + 70) * 4
        XCTAssertGreaterThan(res.rgbaBytes[ringIdx + 3], 200)
    }

    func testDieCutBorderIncreasesOpaqueStickerArea() {
        let sprite = SigilMatteEngine.makeCalibrationSpriteRGBA(size: 64)
        let base = SigilMatteEngine.process(
            rgba: sprite.rgba,
            width: sprite.width,
            height: sprite.height,
            options: SigilMatteOptions(dieCutBorderPixels: 0)
        )
        let bordered = SigilMatteEngine.process(
            rgba: sprite.rgba,
            width: sprite.width,
            height: sprite.height,
            options: SigilMatteOptions(dieCutBorderPixels: 4)
        )
        XCTAssertGreaterThan(bordered.opaquePixelCount, base.opaquePixelCount)
    }

    func testVaultPersistenceRoundTripAndDelete() throws {
        let tmpDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SigilVaultTests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: tmpDir) }

        let store = SigilVaultStore(directoryURL: tmpDir)
        XCTAssertTrue(store.loadAll().isEmpty)

        let item1 = try store.appendVectorSigil(SigilDesign(title: "HexOne", shape: .prismCrest))
        let sprite = SigilMatteEngine.makeCalibrationSpriteRGBA(size: 48)
        let matte = SigilMatteEngine.process(rgba: sprite.rgba, width: 48, height: 48)
        let item2 = try store.appendCutoutSigil(title: "CutSprite", matte: matte)

        let loaded = store.loadAll()
        XCTAssertEqual(loaded.count, 2)
        XCTAssertEqual(loaded[0].id, item2.id)
        XCTAssertTrue(FileManager.default.fileExists(atPath: store.assetDataURL(for: item2.id, ext: "rgba").path))

        let favs = try store.toggleFavorite(id: item1.id)
        XCTAssertEqual(favs.first(where: { $0.id == item1.id })?.isFavorite, true)

        let afterDel = try store.delete(id: item2.id)
        XCTAssertEqual(afterDel.count, 1)
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.assetDataURL(for: item2.id, ext: "rgba").path))
    }
}
