// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import SymonKit

@main
struct RavenCalcApp: App {
    var body: some Scene {
        WindowGroup {
            NavigationStack {
                RavenCalcRootView()
            }
            .preferredColorScheme(.dark)
            .tint(Color(red: 0.16, green: 0.78, blue: 0.48))
        }
    }
}
