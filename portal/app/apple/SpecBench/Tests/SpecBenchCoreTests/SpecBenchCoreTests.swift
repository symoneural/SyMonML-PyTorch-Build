// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import XCTest
@testable import SpecBenchCore

final class SpecBenchCoreTests: XCTestCase {
    func testUnitConversionsAcrossLinearAndAffineDimensions() throws {
        let lenUnits = UnitDimensionEngine.units(for: .length)
        let inch = try XCTUnwrap(lenUnits.first { $0.id == "in" })
        let mm = try XCTUnwrap(lenUnits.first { $0.id == "mm" })
        XCTAssertEqual(UnitDimensionEngine.convert(value: 1.0, from: inch, to: mm), 25.4, accuracy: 1e-6)

        let tempUnits = UnitDimensionEngine.units(for: .temperature)
        let c = try XCTUnwrap(tempUnits.first { $0.id == "c" })
        let f = try XCTUnwrap(tempUnits.first { $0.id == "f" })
        let k = try XCTUnwrap(tempUnits.first { $0.id == "k" })
        XCTAssertEqual(UnitDimensionEngine.convert(value: 100.0, from: c, to: f), 212.0, accuracy: 1e-6)
        XCTAssertEqual(UnitDimensionEngine.convert(value: 0.0, from: c, to: k), 273.15, accuracy: 1e-6)
    }

    func testOhmsLawAndValidationGuards() throws {
        let sol = try EngineeringFormulasEngine.solveOhmsLaw(voltage: 12.0, current: nil, resistance: 4.0, power: nil)
        XCTAssertEqual(sol.currentA, 3.0, accuracy: 1e-9)
        XCTAssertEqual(sol.powerW, 36.0, accuracy: 1e-9)

        XCTAssertThrowsError(try EngineeringFormulasEngine.solveOhmsLaw(voltage: 12.0, current: nil, resistance: 0.0, power: nil))
        XCTAssertThrowsError(try EngineeringFormulasEngine.solveOhmsLaw(voltage: 12.0, current: 2.0, resistance: 6.0, power: nil))
    }

    func testRFStackupThermalAndBitfieldSolvers() throws {
        let rf = EngineeringFormulasEngine.solveRF(dbm: 30.0, distanceMeters: 1000.0, frequencyMHz: 2400.0)
        XCTAssertEqual(rf.watts, 1.0, accuracy: 1e-6)
        XCTAssertEqual(rf.rmsVolts50Ohm, sqrt(50.0), accuracy: 1e-6)
        let fspl = try XCTUnwrap(rf.freeSpaceLossDB)
        XCTAssertEqual(fspl, 100.05, accuracy: 0.1)

        let stack = EngineeringFormulasEngine.analyzeToleranceStackup([
            ToleranceDimensionItem(label: "Housing", nominalMM: 25.0, plusMinusMM: 0.3),
            ToleranceDimensionItem(label: "Gasket", nominalMM: 2.0, plusMinusMM: 0.4),
        ])
        XCTAssertEqual(stack.nominalSumMM, 27.0, accuracy: 1e-9)
        XCTAssertEqual(stack.worstCasePlusMinusMM, 0.7, accuracy: 1e-9)
        XCTAssertEqual(stack.rss3SigmaPlusMinusMM, 0.5, accuracy: 1e-9)

        let thermal = try EngineeringFormulasEngine.solveThermalBudget(
            powerWatts: 100.0,
            ambientC: 30.0,
            rjcCPerW: 0.2,
            rcsCPerW: 0.1,
            rsaCPerW: 0.3
        )
        XCTAssertEqual(thermal.junctionTempC, 90.0, accuracy: 1e-6)
        XCTAssertEqual(thermal.requiredCFMForDeltaT, 17.6, accuracy: 1e-6)

        let bf = try EngineeringFormulasEngine.inspectBitfield("0xDEADBEEF")
        XCTAssertEqual(bf.valueUInt32, 0xDEADBEEF)
        XCTAssertEqual(bf.byteSwappedHex, "0xEFBEADDE")
        XCTAssertTrue(bf.activeBits.contains(0))
    }

    func testNotebookPersistenceAndExports() throws {
        let tmpFile = FileManager.default.temporaryDirectory
            .appendingPathComponent("SpecBenchNotebook-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: tmpFile) }

        let store = SpecNotebookStore(fileURL: tmpFile)
        _ = try store.append(module: "Ohm", inputSummary: "V=12, R=4", outputSummary: "I=3A, P=36W", note: "Benchrail")
        let loaded = store.loadAll()
        XCTAssertEqual(loaded.count, 1)
        let csv = SpecNotebookStore.exportCSV(loaded)
        XCTAssertTrue(csv.contains("Ohm"))
        XCTAssertTrue(csv.contains("\"V=12, R=4\""))
        let md = SpecNotebookStore.exportMarkdown(loaded)
        XCTAssertTrue(md.contains("| Ohm |"))
    }
}
