// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct OhmsLawSolution: Equatable, Sendable {
    public let voltageV: Double
    public let currentA: Double
    public let resistanceOhm: Double
    public let powerW: Double

    public init(voltageV: Double, currentA: Double, resistanceOhm: Double, powerW: Double) {
        self.voltageV = voltageV
        self.currentA = currentA
        self.resistanceOhm = resistanceOhm
        self.powerW = powerW
    }
}

public struct RFPowerSolution: Equatable, Sendable {
    public let dbm: Double
    public let milliwatts: Double
    public let watts: Double
    public let rmsVolts50Ohm: Double
    public let freeSpaceLossDB: Double?

    public init(dbm: Double, milliwatts: Double, watts: Double, rmsVolts50Ohm: Double, freeSpaceLossDB: Double?) {
        self.dbm = dbm
        self.milliwatts = milliwatts
        self.watts = watts
        self.rmsVolts50Ohm = rmsVolts50Ohm
        self.freeSpaceLossDB = freeSpaceLossDB
    }
}

public struct ToleranceDimensionItem: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public var label: String
    public var nominalMM: Double
    public var plusMinusMM: Double

    public init(id: String = UUID().uuidString, label: String, nominalMM: Double, plusMinusMM: Double) {
        self.id = id
        self.label = label
        self.nominalMM = nominalMM
        self.plusMinusMM = abs(plusMinusMM)
    }
}

public struct ToleranceStackupResult: Equatable, Sendable {
    public let nominalSumMM: Double
    public let worstCasePlusMinusMM: Double
    public let rss3SigmaPlusMinusMM: Double
    public let minWorstMM: Double
    public let maxWorstMM: Double
    public let minRSSMM: Double
    public let maxRSSMM: Double

    public init(
        nominalSumMM: Double,
        worstCasePlusMinusMM: Double,
        rss3SigmaPlusMinusMM: Double,
        minWorstMM: Double,
        maxWorstMM: Double,
        minRSSMM: Double,
        maxRSSMM: Double
    ) {
        self.nominalSumMM = nominalSumMM
        self.worstCasePlusMinusMM = worstCasePlusMinusMM
        self.rss3SigmaPlusMinusMM = rss3SigmaPlusMinusMM
        self.minWorstMM = minWorstMM
        self.maxWorstMM = maxWorstMM
        self.minRSSMM = minRSSMM
        self.maxRSSMM = maxRSSMM
    }
}

public struct ThermalBudgetResult: Equatable, Sendable {
    public let totalThermalResistanceCPerW: Double
    public let junctionTempC: Double
    public let marginToMaxC: Double
    public let requiredCFMForDeltaT: Double
}

public struct BitfieldInspection: Equatable, Sendable {
    public let valueUInt32: UInt32
    public let signedInt32: Int32
    public let hexString: String
    public let binaryString: String
    public let octalString: String
    public let activeBits: [Int]
    public let byteSwappedHex: String
}

public enum EngineeringFormulaError: Error, Equatable, Sendable, CustomStringConvertible {
    case invalidInput(String)

    public var description: String {
        switch self {
        case .invalidInput(let msg): return msg
        }
    }
}

public enum EngineeringFormulasEngine {
    public static func solveOhmsLaw(voltage: Double?, current: Double?, resistance: Double?, power: Double?) throws -> OhmsLawSolution {
        let provided = [voltage, current, resistance, power].compactMap { $0 }
        guard provided.count == 2 else {
            throw EngineeringFormulaError.invalidInput("Provide exact values in any 2 fields to solve the remaining 2.")
        }

        switch (voltage, current, resistance, power) {
        case (.some(let v), .some(let i), nil, nil):
            guard abs(i) > 1e-12 else { throw EngineeringFormulaError.invalidInput("Current cannot be 0 when solving R.") }
            return OhmsLawSolution(voltageV: v, currentA: i, resistanceOhm: v / i, powerW: v * i)
        case (.some(let v), nil, .some(let r), nil):
            guard r > 0 else { throw EngineeringFormulaError.invalidInput("Resistance must be > 0.") }
            let i = v / r
            return OhmsLawSolution(voltageV: v, currentA: i, resistanceOhm: r, powerW: v * i)
        case (.some(let v), nil, nil, .some(let p)):
            guard abs(v) > 1e-12 else { throw EngineeringFormulaError.invalidInput("Voltage cannot be 0 when solving I.") }
            let i = p / v
            guard abs(i) > 1e-12 else { throw EngineeringFormulaError.invalidInput("Power is zero; resistance unbounded.") }
            return OhmsLawSolution(voltageV: v, currentA: i, resistanceOhm: v / i, powerW: p)
        case (nil, .some(let i), .some(let r), nil):
            guard r > 0 else { throw EngineeringFormulaError.invalidInput("Resistance must be > 0.") }
            let v = i * r
            return OhmsLawSolution(voltageV: v, currentA: i, resistanceOhm: r, powerW: v * i)
        case (nil, .some(let i), nil, .some(let p)):
            guard abs(i) > 1e-12 else { throw EngineeringFormulaError.invalidInput("Current cannot be 0 when solving V/R.") }
            let v = p / i
            return OhmsLawSolution(voltageV: v, currentA: i, resistanceOhm: p / (i * i), powerW: p)
        case (nil, nil, .some(let r), .some(let p)):
            guard r > 0, p >= 0 else { throw EngineeringFormulaError.invalidInput("Resistance must be > 0 and Power >= 0.") }
            let i = sqrt(p / r)
            return OhmsLawSolution(voltageV: i * r, currentA: i, resistanceOhm: r, powerW: p)
        default:
            throw EngineeringFormulaError.invalidInput("Leave exactly 2 fields blank to solve.")
        }
    }

    public static func solveRF(dbm: Double, distanceMeters: Double? = nil, frequencyMHz: Double? = nil) -> RFPowerSolution {
        let mw = pow(10.0, dbm / 10.0)
        let w = mw / 1000.0
        let vrms = sqrt(w * 50.0)
        var fspl: Double? = nil
        if let d = distanceMeters, let f = frequencyMHz, d > 0, f > 0 {
            let dKm = d / 1000.0
            fspl = 20.0 * log10(dKm) + 20.0 * log10(f) + 32.44778322188337
        }
        return RFPowerSolution(dbm: dbm, milliwatts: mw, watts: w, rmsVolts50Ohm: vrms, freeSpaceLossDB: fspl)
    }

    public static func analyzeToleranceStackup(_ items: [ToleranceDimensionItem]) -> ToleranceStackupResult {
        let nominal = items.reduce(0.0) { $0 + $1.nominalMM }
        let wc = items.reduce(0.0) { $0 + abs($1.plusMinusMM) }
        let rss = sqrt(items.reduce(0.0) { $0 + ($1.plusMinusMM * $1.plusMinusMM) })
        return ToleranceStackupResult(
            nominalSumMM: nominal,
            worstCasePlusMinusMM: wc,
            rss3SigmaPlusMinusMM: rss,
            minWorstMM: nominal - wc,
            maxWorstMM: nominal + wc,
            minRSSMM: nominal - rss,
            maxRSSMM: nominal + rss
        )
    }

    public static func solveThermalBudget(
        powerWatts: Double,
        ambientC: Double,
        rjcCPerW: Double,
        rcsCPerW: Double,
        rsaCPerW: Double,
        maxJunctionC: Double = 105.0,
        targetAirDeltaC: Double = 10.0
    ) throws -> ThermalBudgetResult {
        guard powerWatts >= 0, rjcCPerW >= 0, rcsCPerW >= 0, rsaCPerW >= 0, targetAirDeltaC > 0 else {
            throw EngineeringFormulaError.invalidInput("Thermal parameters must be non-negative and ΔT > 0.")
        }
        let rTotal = rjcCPerW + rcsCPerW + rsaCPerW
        let tj = ambientC + powerWatts * rTotal
        // Standard sea-level dry air constant: CFM ≈ 1.76 * P_watts / ΔT_C
        let cfm = (1.76 * powerWatts) / targetAirDeltaC
        return ThermalBudgetResult(
            totalThermalResistanceCPerW: rTotal,
            junctionTempC: tj,
            marginToMaxC: maxJunctionC - tj,
            requiredCFMForDeltaT: cfm
        )
    }

    public static func inspectBitfield(_ rawString: String) throws -> BitfieldInspection {
        let trimmed = rawString.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            throw EngineeringFormulaError.invalidInput("Enter decimal, 0xHex, or 0bBinary integer.")
        }
        let parsed: UInt32?
        if trimmed.lowercased().hasPrefix("0x") {
            parsed = UInt32(trimmed.dropFirst(2), radix: 16)
        } else if trimmed.lowercased().hasPrefix("0b") {
            let cleanBin = trimmed.dropFirst(2).replacingOccurrences(of: "_", with: "")
            parsed = UInt32(cleanBin, radix: 2)
        } else {
            parsed = UInt32(trimmed, radix: 10)
        }
        guard let val = parsed else {
            throw EngineeringFormulaError.invalidInput("Unable to parse unsigned 32-bit value from '\(trimmed)'.")
        }
        let signed = Int32(bitPattern: val)
        let active = (0..<32).filter { (val >> $0) & 1 == 1 }
        let hex = String(format: "0x%08X", val)
        let binRaw = String(val, radix: 2)
        let padded = String(repeating: "0", count: max(0, 32 - binRaw.count)) + binRaw
        let groupedBin = stride(from: 0, to: 32, by: 4).map { idx -> String in
            let start = padded.index(padded.startIndex, offsetBy: idx)
            let end = padded.index(start, offsetBy: 4)
            return String(padded[start..<end])
        }.joined(separator: "_")
        let swapped = val.byteSwapped
        return BitfieldInspection(
            valueUInt32: val,
            signedInt32: signed,
            hexString: hex,
            binaryString: "0b" + groupedBin,
            octalString: "0o" + String(val, radix: 8),
            activeBits: active,
            byteSwappedHex: String(format: "0x%08X", swapped)
        )
    }
}
