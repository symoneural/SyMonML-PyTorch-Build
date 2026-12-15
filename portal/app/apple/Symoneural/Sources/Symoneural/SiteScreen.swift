// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SwiftUI
import WebKit

/// What the native chrome around the site is showing.
@MainActor
@Observable
final class SiteModel {
    static let home = URL(string: "https://symoneural.com/")!

    enum Phase: Equatable {
        case launching
        case ready
        case offline(String)
    }

    var phase: Phase = .launching
    /// Set while a full-page navigation is on another site (a connector's sign-in, Stripe checkout).
    var externalHost: String?
    weak var webView: WKWebView?
    var lastURL: URL?

    static func isOwnSite(_ url: URL?) -> Bool {
        guard let host = url?.host?.lowercased() else { return true }
        return host == "symoneural.com" || host.hasSuffix(".symoneural.com")
    }

    func retry() {
        phase = .launching
        webView?.load(URLRequest(url: lastURL ?? Self.home))
    }

    func returnHome() {
        externalHost = nil
        webView?.load(URLRequest(url: Self.home))
    }
}

struct SiteScreen: View {
    @State private var model = SiteModel()

    var body: some View {
        ZStack {
            SymonTheme.bg.ignoresSafeArea()

            VStack(spacing: 0) {
                if let host = model.externalHost {
                    ExternalSiteBar(host: host, onBack: model.returnHome)
                }
                // The page lays out its own home-indicator padding (env(safe-area-inset-bottom)),
                // so the web view runs to the bottom edge; the status bar area stays native.
                SiteWebView(model: model)
                    .ignoresSafeArea(.container, edges: .bottom)
            }

            switch model.phase {
            case .launching:
                LaunchView().transition(.opacity)
            case .offline(let message):
                OfflineView(message: message, retry: model.retry)
            case .ready:
                EmptyView()
            }
        }
        .animation(.easeOut(duration: 0.25), value: model.phase)
        .animation(.easeOut(duration: 0.2), value: model.externalHost)
    }
}

private struct ExternalSiteBar: View {
    let host: String
    let onBack: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Button(action: onBack) {
                Label("SyMoNeuRaL", systemImage: "chevron.left")
                    .font(.subheadline.weight(.semibold))
            }
            .tint(SymonTheme.green)
            Spacer(minLength: 8)
            Image(systemName: "lock.fill")
                .font(.caption2)
                .foregroundStyle(SymonTheme.fgSecondary)
            Text(host)
                .font(.footnote)
                .foregroundStyle(SymonTheme.fgSecondary)
                .lineLimit(1)
                .truncationMode(.middle)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(SymonTheme.surface)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Color.white.opacity(0.08)).frame(height: 0.5)
        }
    }
}

private struct LaunchView: View {
    var body: some View {
        ZStack {
            SymonTheme.bg.ignoresSafeArea()
            VStack(spacing: 14) {
                Text("SyMoNeuRaL")
                    .font(.title2.weight(.semibold))
                    .foregroundStyle(SymonTheme.fg)
                ProgressView().tint(SymonTheme.green)
            }
        }
    }
}

private struct OfflineView: View {
    let message: String
    let retry: () -> Void

    var body: some View {
        ZStack {
            SymonTheme.bg.ignoresSafeArea()
            VStack(spacing: 14) {
                Image(systemName: "wifi.exclamationmark")
                    .font(.system(size: 40))
                    .foregroundStyle(SymonTheme.fgSecondary)
                Text("Can't reach Symon")
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(SymonTheme.fg)
                Text(message)
                    .font(.footnote)
                    .foregroundStyle(SymonTheme.fgSecondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 32)
                Button("Try again", action: retry)
                    .buttonStyle(.borderedProminent)
                    .tint(SymonTheme.green)
                    .foregroundStyle(.black)
                    .padding(.top, 6)
            }
        }
    }
}
