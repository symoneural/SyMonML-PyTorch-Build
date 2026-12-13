// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
// Cross-platform Apple-HIG & iMessage design tokens synchronized with `portal/design/symon-design-tokens.json`.

import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
#if canImport(SwiftUI)
import SwiftUI
#endif

/// Canonical hex and semantic tokens shared between SyMoNeuRaL web CSS and Apple SwiftUI apps.
public enum SymonDesignTokens {
    public enum ColorHex {
        public static let canvas = "#171715"
        public static let surfacePrimary = "#1E1E1C"
        public static let surfaceElevated = "#22221F"
        public static let surfaceComposer = "#232320"
        public static let surfaceCode = "#121210"
        public static let surfaceTool = "#1B1B18"
        public static let surfaceArtifact = "#171B18"
        public static let surfaceAttachment = "#262622"
        public static let bubbleUserBg = "#1B2E22"
        public static let bubbleUserText = "#F3F8F5"
        public static let textPrimary = "#ECEAE4"
        public static let textSecondary = "#A8A69E"
        public static let textTertiary = "#76746C"
        public static let accentEmerald = "#2DBE60"
        public static let accentAmber = "#E5A03C"
        public static let accentRed = "#E06060"
        public static let link = "#6DB6FF"
        public static let citationFg = "#93C5FD"
    }

    public enum Spacing {
        public static let xs: Double = 4
        public static let sm: Double = 8
        public static let md: Double = 12
        public static let lg: Double = 16
        public static let xl: Double = 20
        public static let xxl: Double = 24
        public static let threadMaxWidth: Double = 720
        public static let bubbleMaxWidth: Double = 560
        public static let touchTargetMin: Double = 44
    }

    public enum Radius {
        public static let sm: Double = 8
        public static let md: Double = 12
        public static let lg: Double = 16
        public static let bubble: Double = 18
        public static let bubbleTail: Double = 5
        public static let composer: Double = 22
    }

    public enum Typography {
        public static let bodySize: Double = 15.5
        public static let userBubbleSize: Double = 15.0
        public static let codeSize: Double = 13.0
        public static let metaSize: Double = 11.5
    }

    public enum IconSize {
        public static let inlineAction: Double = 15
        public static let toolbarControl: Double = 18
        public static let composerTrigger: Double = 18
    }
}

#if canImport(SwiftUI)
@available(iOS 17.0, macOS 14.0, *)
public extension Color {
    static let symonCanvas = Color(red: 0.090, green: 0.090, blue: 0.082)
    static let symonSurfacePrimary = Color(red: 0.118, green: 0.118, blue: 0.110)
    static let symonSurfaceElevated = Color(red: 0.133, green: 0.133, blue: 0.122)
    static let symonSurfaceComposer = Color(red: 0.137, green: 0.137, blue: 0.125)
    static let symonSurfaceCode = Color(red: 0.071, green: 0.071, blue: 0.063)
    static let symonBubbleUser = Color(red: 0.106, green: 0.180, blue: 0.133)
    static let symonTextPrimary = Color(red: 0.925, green: 0.918, blue: 0.894)
    static let symonTextSecondary = Color(red: 0.659, green: 0.651, blue: 0.620)
    static let symonTextTertiary = Color(red: 0.463, green: 0.455, blue: 0.424)
    static let symonAccentEmerald = Color(red: 0.176, green: 0.745, blue: 0.376)
    static let symonAccentAmber = Color(red: 0.898, green: 0.627, blue: 0.235)
    static let symonLink = Color(red: 0.427, green: 0.714, blue: 1.000)
}
#endif
