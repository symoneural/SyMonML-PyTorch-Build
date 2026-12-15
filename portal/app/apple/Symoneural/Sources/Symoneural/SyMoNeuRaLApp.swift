// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI

enum SymonTheme {
    // The website's palette (portal/web/src/styles), so native chrome and web content meet without a seam.
    static let bg = Color(red: 0x17 / 255.0, green: 0x17 / 255.0, blue: 0x15 / 255.0)
    static let bgUIColor = UIColor(red: 0x17 / 255.0, green: 0x17 / 255.0, blue: 0x15 / 255.0, alpha: 1)
    static let surface = Color(red: 0x1E / 255.0, green: 0x1E / 255.0, blue: 0x1C / 255.0)
    static let fg = Color(red: 0xEC / 255.0, green: 0xEA / 255.0, blue: 0xE4 / 255.0)
    static let fgSecondary = Color(red: 0xA8 / 255.0, green: 0xA4 / 255.0, blue: 0x9B / 255.0)
    static let green = Color(red: 0x4A / 255.0, green: 0xDE / 255.0, blue: 0x80 / 255.0)
}

@main
struct SyMoNeuRaLApp: App {
    var body: some Scene {
        WindowGroup {
            SiteScreen()
                .preferredColorScheme(.dark)
        }
    }
}
