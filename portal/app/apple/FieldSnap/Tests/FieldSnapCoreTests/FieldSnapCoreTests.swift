// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation
import XCTest
@testable import FieldSnapCore

final class FieldSnapCoreTests: XCTestCase {
    func testExifGPSInspectionAndOneTapScrubbing() throws {
        let sample = ExifScrubberEngine.syntheticSampleJPEG(includeGPS: true, includeXMP: true, includeICC: true)
        let before = ExifScrubberEngine.inspect(jpegData: sample)

        XCTAssertTrue(before.isValidJPEG)
        XCTAssertTrue(before.hasEXIF)
        XCTAssertTrue(before.hasGPS)
        XCTAssertTrue(before.hasXMP)
        XCTAssertTrue(before.hasICCProfile)
        XCTAssertTrue(before.hasComments)
        XCTAssertEqual(before.risk, .high)
        XCTAssertEqual(before.cameraMake, "Apple")
        XCTAssertEqual(before.cameraModel, "iPhone 16 Pro")

        let gps = try XCTUnwrap(before.gps)
        XCTAssertEqual(gps.latitude, 37.7749, accuracy: 0.0005)
        XCTAssertEqual(gps.longitude, -122.4194, accuracy: 0.0005)
        XCTAssertEqual(try XCTUnwrap(gps.altitudeMeters), 16.0, accuracy: 0.01)

        // Scrub while preserving ICC color profile
        let result = try ExifScrubberEngine.scrub(jpegData: sample, options: ScrubOptions(preserveColorProfile: true))
        XCTAssertGreaterThan(result.bytesRemoved, 0)
        XCTAssertTrue(result.afterReport.isValidJPEG)
        XCTAssertFalse(result.afterReport.hasEXIF)
        XCTAssertFalse(result.afterReport.hasGPS)
        XCTAssertFalse(result.afterReport.hasXMP)
        XCTAssertFalse(result.afterReport.hasComments)
        XCTAssertTrue(result.afterReport.hasICCProfile)
        XCTAssertEqual(result.afterReport.risk, .clean)

        // Scrub including ICC color profile
        let strictResult = try ExifScrubberEngine.scrub(jpegData: sample, options: ScrubOptions(preserveColorProfile: false))
        XCTAssertFalse(strictResult.afterReport.hasICCProfile)
        XCTAssertLessThan(strictResult.scrubbedBytes, result.scrubbedBytes)

        // Invalid JPEG guard
        XCTAssertThrowsError(try ExifScrubberEngine.scrub(jpegData: Data([0x00, 0x01, 0x02, 0x03]))) { err in
            XCTAssertEqual(err as? ExifScrubberError, .invalidJPEG)
        }
    }

    func testBatchAspectCropPlannerAndRGBAPixelCrop() throws {
        let presets = AspectCropEngine.standardPresets
        let specs = try AspectCropEngine.batchPlan(
            sourceWidth: 4032,
            sourceHeight: 3024,
            presets: presets,
            anchor: .center
        )
        XCTAssertEqual(specs.count, presets.count)

        let square = try XCTUnwrap(specs.first { $0.preset.id == "marketplace_square" })
        XCTAssertEqual(square.pixelRect.width, 3024)
        XCTAssertEqual(square.pixelRect.height, 3024)
        XCTAssertEqual(square.pixelRect.x, 504)
        XCTAssertEqual(square.pixelRect.y, 0)
        XCTAssertNil(square.qualityWarning)

        // Small source triggers low DPI print warning on 8x10 print
        let lowResSpecs = try AspectCropEngine.batchPlan(
            sourceWidth: 1000,
            sourceHeight: 1000,
            presets: [try XCTUnwrap(presets.first { $0.id == "print_8x10" })]
        )
        let lowPrint = try XCTUnwrap(lowResSpecs.first)
        XCTAssertNotNil(lowPrint.effectiveDPI)
        XCTAssertNotNil(lowPrint.qualityWarning)

        // Anchor alignment check
        let leftRect = try AspectCropEngine.calculateCrop(sourceWidth: 200, sourceHeight: 100, aspectWidth: 1, aspectHeight: 1, anchor: .left)
        XCTAssertEqual(leftRect, PixelRect(x: 0, y: 0, width: 100, height: 100))
        let rightRect = try AspectCropEngine.calculateCrop(sourceWidth: 200, sourceHeight: 100, aspectWidth: 1, aspectHeight: 1, anchor: .right)
        XCTAssertEqual(rightRect, PixelRect(x: 100, y: 0, width: 100, height: 100))

        // Pure-Swift RGBA pixel crop check (4x4 image, crop 2x2 at (1,1))
        var rgba = [UInt8](repeating: 0, count: 4 * 4 * 4)
        for y in 0..<4 {
            for x in 0..<4 {
                let idx = (y * 4 + x) * 4
                rgba[idx] = UInt8(x * 50)
                rgba[idx + 1] = UInt8(y * 50)
                rgba[idx + 2] = 255
                rgba[idx + 3] = 255
            }
        }
        let cropped = try AspectCropEngine.cropRGBA(
            bytes: rgba,
            sourceWidth: 4,
            sourceHeight: 4,
            rect: PixelRect(x: 1, y: 1, width: 2, height: 2)
        )
        XCTAssertEqual(cropped.count, 2 * 2 * 4)
        // Top-left of cropped should be (x=1, y=1) => R=50, G=50
        XCTAssertEqual(cropped[0], 50)
        XCTAssertEqual(cropped[1], 50)
        // Bottom-right of cropped should be (x=2, y=2) => R=100, G=100
        XCTAssertEqual(cropped[12], 100)
        XCTAssertEqual(cropped[13], 100)
    }

    func testOfflineExpenseVaultPersistenceSummaryAndCSVExport() throws {
        let tmpFile = FileManager.default.temporaryDirectory
            .appendingPathComponent("FieldSnapExpenses-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: tmpFile) }

        let store = ExpenseVaultStore(fileURL: tmpFile)
        let fixedDate = Date(timeIntervalSince1970: 1_760_400_000)

        let e1 = ExpenseEntry(
            expenseDate: fixedDate,
            title: "USPS Priority Mail, Insured",
            merchant: "USPS \"Downtown\"",
            category: .shipping,
            amount: 14.85,
            currency: "USD",
            tripOrListingTag: "eBay-Camera-01",
            receiptFilename: "receipt_01.jpg",
            receiptScrubbed: true,
            notes: "Box + bubble wrap",
            isReimbursable: true
        )
        let e2 = ExpenseEntry(
            expenseDate: fixedDate,
            title: "Train Pass",
            merchant: "SBB Rail",
            category: .travel,
            amount: 42.50,
            currency: "EUR",
            tripOrListingTag: "Zurich-2026",
            receiptScrubbed: false,
            notes: "Airport transfer",
            isReimbursable: false
        )

        _ = try store.add(e1)
        let all = try store.add(e2)
        XCTAssertEqual(all.count, 2)

        let reloaded = store.loadAll()
        XCTAssertEqual(reloaded.count, 2)

        let summary = ExpenseVaultStore.summarize(reloaded)
        XCTAssertEqual(summary.totalEntries, 2)
        XCTAssertEqual(summary.scrubbedReceiptCount, 1)
        XCTAssertEqual(summary.currencyTotals.count, 2)

        let filtered = ExpenseVaultStore.filter(reloaded, query: "ebay", category: .shipping)
        XCTAssertEqual(filtered.count, 1)
        XCTAssertEqual(filtered.first?.id, e1.id)

        let csv = ExpenseVaultStore.exportCSV(reloaded)
        XCTAssertTrue(csv.contains("Date,Title,Merchant,Category,Amount,Currency,TripOrListing,Reimbursable,ReceiptScrubbed,Notes"))
        XCTAssertTrue(csv.contains("\"USPS Priority Mail, Insured\""))
        XCTAssertTrue(csv.contains("\"USPS \"\"Downtown\"\"\""))
        XCTAssertTrue(csv.contains("14.85"))

        let md = ExpenseVaultStore.exportMarkdown(reloaded)
        XCTAssertTrue(md.contains("# FieldSnap Offline Expense Report"))
        XCTAssertTrue(md.contains("**USD:** 14.85"))

        let afterToggle = try store.toggleReimbursable(id: e2.id)
        XCTAssertEqual(afterToggle.first(where: { $0.id == e2.id })?.isReimbursable, true)

        let afterDelete = try store.delete(id: e1.id)
        XCTAssertEqual(afterDelete.count, 1)
    }
}
