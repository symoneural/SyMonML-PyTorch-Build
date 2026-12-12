// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum EngineeringDimension: String, CaseIterable, Codable, Sendable, Identifiable {
    case length
    case mass
    case temperature
    case pressure
    case torqueEnergy
    case flowRate
    case electrical
    case dataThroughput

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .length: return "Length"
        case .mass: return "Mass"
        case .temperature: return "Temperature"
        case .pressure: return "Pressure"
        case .torqueEnergy: return "Torque & Energy"
        case .flowRate: return "Flow Rate"
        case .electrical: return "Electrical"
        case .dataThroughput: return "Throughput"
        }
    }

    public var units: [EngineeringUnit] {
        UnitDimensionEngine.units(for: self)
    }
}

public struct EngineeringUnit: Hashable, Identifiable, Sendable {
    public let id: String
    public let symbol: String
    public let name: String
    public let scaleToBase: Double
    public let offsetToBase: Double

    public init(id: String, symbol: String, name: String, scaleToBase: Double, offsetToBase: Double = 0) {
        self.id = id
        self.symbol = symbol
        self.name = name
        self.scaleToBase = scaleToBase
        self.offsetToBase = offsetToBase
    }

    public func toBase(_ value: Double) -> Double {
        (value + offsetToBase) * scaleToBase
    }

    public func fromBase(_ baseValue: Double) -> Double {
        (baseValue / scaleToBase) - offsetToBase
    }
}

public struct UnitConversionRow: Identifiable, Equatable, Sendable {
    public let id: String
    public let symbol: String
    public let name: String
    public let value: Double

    public init(id: String, symbol: String, name: String, value: Double) {
        self.id = id
        self.symbol = symbol
        self.name = name
        self.value = value
    }
}

public enum UnitDimensionEngine {
    private static let catalog: [EngineeringDimension: [EngineeringUnit]] = [
        .length: [
            EngineeringUnit(id: "mm", symbol: "mm", name: "Millimeter", scaleToBase: 0.001),
            EngineeringUnit(id: "cm", symbol: "cm", name: "Centimeter", scaleToBase: 0.01),
            EngineeringUnit(id: "m", symbol: "m", name: "Meter", scaleToBase: 1.0),
            EngineeringUnit(id: "km", symbol: "km", name: "Kilometer", scaleToBase: 1000.0),
            EngineeringUnit(id: "mil", symbol: "mil", name: "Thou / Mil", scaleToBase: 0.0000254),
            EngineeringUnit(id: "in", symbol: "in", name: "Inch", scaleToBase: 0.0254),
            EngineeringUnit(id: "ft", symbol: "ft", name: "Foot", scaleToBase: 0.3048),
            EngineeringUnit(id: "yd", symbol: "yd", name: "Yard", scaleToBase: 0.9144),
            EngineeringUnit(id: "mi", symbol: "mi", name: "Mile", scaleToBase: 1609.344),
        ],
        .mass: [
            EngineeringUnit(id: "mg", symbol: "mg", name: "Milligram", scaleToBase: 1e-6),
            EngineeringUnit(id: "g", symbol: "g", name: "Gram", scaleToBase: 0.001),
            EngineeringUnit(id: "kg", symbol: "kg", name: "Kilogram", scaleToBase: 1.0),
            EngineeringUnit(id: "oz", symbol: "oz", name: "Ounce", scaleToBase: 0.028349523125),
            EngineeringUnit(id: "lb", symbol: "lb", name: "Pound", scaleToBase: 0.45359237),
            EngineeringUnit(id: "ton_metric", symbol: "t", name: "Metric Tonne", scaleToBase: 1000.0),
        ],
        .temperature: [
            EngineeringUnit(id: "c", symbol: "°C", name: "Celsius", scaleToBase: 1.0, offsetToBase: 273.15),
            EngineeringUnit(id: "f", symbol: "°F", name: "Fahrenheit", scaleToBase: 5.0 / 9.0, offsetToBase: 459.67),
            EngineeringUnit(id: "k", symbol: "K", name: "Kelvin", scaleToBase: 1.0, offsetToBase: 0.0),
            EngineeringUnit(id: "r", symbol: "°R", name: "Rankine", scaleToBase: 5.0 / 9.0, offsetToBase: 0.0),
        ],
        .pressure: [
            EngineeringUnit(id: "pa", symbol: "Pa", name: "Pascal", scaleToBase: 1.0),
            EngineeringUnit(id: "kpa", symbol: "kPa", name: "Kilopascal", scaleToBase: 1e3),
            EngineeringUnit(id: "mpa", symbol: "MPa", name: "Megapascal", scaleToBase: 1e6),
            EngineeringUnit(id: "gpa", symbol: "GPa", name: "Gigapascal", scaleToBase: 1e9),
            EngineeringUnit(id: "bar", symbol: "bar", name: "Bar", scaleToBase: 1e5),
            EngineeringUnit(id: "psi", symbol: "psi", name: "Pounds / sq in", scaleToBase: 6894.757293168),
            EngineeringUnit(id: "ksi", symbol: "ksi", name: "Kips / sq in", scaleToBase: 6894757.293168),
            EngineeringUnit(id: "atm", symbol: "atm", name: "Atmosphere", scaleToBase: 101325.0),
        ],
        .torqueEnergy: [
            EngineeringUnit(id: "j", symbol: "J", name: "Joule / N·m", scaleToBase: 1.0),
            EngineeringUnit(id: "kj", symbol: "kJ", name: "Kilojoule", scaleToBase: 1000.0),
            EngineeringUnit(id: "lbf_ft", symbol: "lbf·ft", name: "Foot-Pound", scaleToBase: 1.3558179483314),
            EngineeringUnit(id: "lbf_in", symbol: "lbf·in", name: "Inch-Pound", scaleToBase: 0.1129848290276),
            EngineeringUnit(id: "wh", symbol: "Wh", name: "Watt-Hour", scaleToBase: 3600.0),
            EngineeringUnit(id: "kwh", symbol: "kWh", name: "Kilowatt-Hour", scaleToBase: 3.6e6),
            EngineeringUnit(id: "btu", symbol: "BTU", name: "BTU (IT)", scaleToBase: 1055.05585262),
        ],
        .flowRate: [
            EngineeringUnit(id: "l_min", symbol: "L/min", name: "Liters / min", scaleToBase: 1.0),
            EngineeringUnit(id: "m3_h", symbol: "m³/h", name: "Cubic meters / hr", scaleToBase: 1000.0 / 60.0),
            EngineeringUnit(id: "gpm", symbol: "GPM", name: "US Gallons / min", scaleToBase: 3.785411784),
            EngineeringUnit(id: "cfm", symbol: "CFM", name: "Cubic feet / min", scaleToBase: 28.316846592),
        ],
        .electrical: [
            EngineeringUnit(id: "mv", symbol: "mV", name: "Millivolt", scaleToBase: 0.001),
            EngineeringUnit(id: "v", symbol: "V", name: "Volt", scaleToBase: 1.0),
            EngineeringUnit(id: "kv", symbol: "kV", name: "Kilovolt", scaleToBase: 1000.0),
        ],
        .dataThroughput: [
            EngineeringUnit(id: "bps", symbol: "bps", name: "Bits / sec", scaleToBase: 1.0),
            EngineeringUnit(id: "kbps", symbol: "kbps", name: "Kilobits / sec", scaleToBase: 1e3),
            EngineeringUnit(id: "mbps", symbol: "Mbps", name: "Megabits / sec", scaleToBase: 1e6),
            EngineeringUnit(id: "gbps", symbol: "Gbps", name: "Gigabits / sec", scaleToBase: 1e9),
            EngineeringUnit(id: "mib_s", symbol: "MiB/s", name: "Mebibytes / sec", scaleToBase: 8.0 * 1024.0 * 1024.0),
        ],
    ]

    public static func units(for dimension: EngineeringDimension) -> [EngineeringUnit] {
        catalog[dimension] ?? []
    }

    public static func convert(value: Double, from: EngineeringUnit, to: EngineeringUnit) -> Double {
        to.fromBase(from.toBase(value))
    }

    public static func convertAll(value: Double, from: EngineeringUnit, in dimension: EngineeringDimension) -> [UnitConversionRow] {
        let base = from.toBase(value)
        return units(for: dimension).map { unit in
            UnitConversionRow(
                id: unit.id,
                symbol: unit.symbol,
                name: unit.name,
                value: unit.fromBase(base)
            )
        }
    }
}
