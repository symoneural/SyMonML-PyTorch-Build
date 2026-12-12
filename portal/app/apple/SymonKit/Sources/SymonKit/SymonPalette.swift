// SPDX-License-Identifier: Apache-2.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

/// Canonical warm-charcoal editorial palette tokens shared across SyMoNeuRaL Apple targets.
public enum SymonPalette {
    public typealias RGB = (red: Double, green: Double, blue: Double)

    public static let bgHex = "#171715"
    public static let surfaceHex = "#1E1E1C"
    public static let surfaceElevatedHex = "#262623"
    public static let borderHex = "#2E2E2A"
    public static let fgHex = "#ECEAE4"
    public static let fgSecondaryHex = "#A8A49B"
    public static let greenHex = "#2DBE60"
    public static let amberHex = "#E5A03C"

    public static let bgRGB: RGB = (0x17 / 255.0, 0x17 / 255.0, 0x15 / 255.0)
    public static let surfaceRGB: RGB = (0x1E / 255.0, 0x1E / 255.0, 0x1C / 255.0)
    public static let surfaceElevatedRGB: RGB = (0x26 / 255.0, 0x26 / 255.0, 0x23 / 255.0)
    public static let borderRGB: RGB = (0x2E / 255.0, 0x2E / 255.0, 0x2A / 255.0)
    public static let fgRGB: RGB = (0xEC / 255.0, 0xEA / 255.0, 0xE4 / 255.0)
    public static let fgSecondaryRGB: RGB = (0xA8 / 255.0, 0xA4 / 255.0, 0x9B / 255.0)
    public static let greenRGB: RGB = (0x2D / 255.0, 0xBE / 255.0, 0x60 / 255.0)
    public static let amberRGB: RGB = (0xE5 / 255.0, 0xA0 / 255.0, 0x3C / 255.0)
}
