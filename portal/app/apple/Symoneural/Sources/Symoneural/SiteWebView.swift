// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import SafariServices
import SwiftUI
import WebKit

/// The website itself, in a WKWebView with the native behaviour a browser tab would not give it:
/// sign-in that persists, swipe back/forward, links that open in a Safari sheet, downloads that go
/// to the share sheet, JS dialogs as native alerts, and a clean recovery when the network drops.
struct SiteWebView: UIViewRepresentable {
    let model: SiteModel

    func makeCoordinator() -> Coordinator {
        Coordinator(model: model)
    }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()  // persistent: the session cookie survives relaunches
        config.allowsInlineMediaPlayback = true
        // "Safari" keeps providers' sign-in pages from treating the app as a blocked embedded browser;
        // "SymoneuralApp" lets the site and its logs tell the app apart.
        config.applicationNameForUserAgent = "Mobile/15E148 Safari/604.1 SymoneuralApp/3.0"

        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.allowsBackForwardNavigationGestures = true
        webView.isOpaque = false
        webView.backgroundColor = SymonTheme.bgUIColor
        webView.scrollView.backgroundColor = SymonTheme.bgUIColor
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        if #available(iOS 16.4, *) {
            webView.isInspectable = true
        }

        model.webView = webView
        webView.load(URLRequest(url: SiteModel.home))
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {}

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
        private let model: SiteModel
        private var downloadDestinations: [ObjectIdentifier: URL] = [:]

        init(model: SiteModel) {
            self.model = model
        }

        // MARK: Navigation policy

        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
        ) {
            guard let url = navigationAction.request.url else {
                decisionHandler(.cancel)
                return
            }
            if navigationAction.shouldPerformDownload {
                decisionHandler(.download)
                return
            }
            let scheme = url.scheme?.lowercased() ?? ""
            if ["about", "blob", "data"].contains(scheme) {
                decisionHandler(.allow)
                return
            }
            guard scheme == "http" || scheme == "https" else {
                // mailto:, tel:, sms:, App Store links: hand them to iOS.
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            if navigationAction.targetFrame == nil {
                // target="_blank" (links inside Symon's answers, a connector's docs): Safari sheet,
                // or this view if it is our own site.
                openNewWindow(url, in: webView)
                decisionHandler(.cancel)
                return
            }
            // Same-tab navigations, our own and other sites alike, stay here. A connector's OAuth
            // sign-in must finish in this cookie jar to land back on the signed-in session.
            decisionHandler(.allow)
        }

        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationResponse: WKNavigationResponse,
            decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
        ) {
            if let http = navigationResponse.response as? HTTPURLResponse,
               let disposition = http.value(forHTTPHeaderField: "Content-Disposition"),
               disposition.lowercased().hasPrefix("attachment") {
                decisionHandler(.download)
                return
            }
            decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
        }

        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
            download.delegate = self
        }

        func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
            download.delegate = self
        }

        // MARK: Navigation lifecycle

        func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
            trackLocation(of: webView)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            trackLocation(of: webView)
            model.phase = .ready
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            handleFailure(error)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            handleFailure(error)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            // iOS reclaimed the page's process while backgrounded: bring it back instead of a blank screen.
            webView.reload()
        }

        private func trackLocation(of webView: WKWebView) {
            guard let url = webView.url else { return }
            model.externalHost = SiteModel.isOwnSite(url) ? nil : url.host
            if SiteModel.isOwnSite(url) {
                model.lastURL = url
            }
        }

        private func handleFailure(_ error: Error) {
            let ns = error as NSError
            // Cancelled (a newer navigation replaced this one) and "frame load interrupted"
            // (a response became a download) are not failures.
            if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return }
            if ns.domain == "WebKitErrorDomain" && ns.code == 102 { return }
            model.phase = .offline(ns.localizedDescription)
        }

        // MARK: New windows and JS dialogs

        func webView(
            _ webView: WKWebView,
            createWebViewWith configuration: WKWebViewConfiguration,
            for navigationAction: WKNavigationAction,
            windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if let url = navigationAction.request.url {
                openNewWindow(url, in: webView)
            }
            return nil
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptAlertPanelWithMessage message: String,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping () -> Void
        ) {
            let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
            present(alert, orElse: completionHandler)
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptConfirmPanelWithMessage message: String,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping (Bool) -> Void
        ) {
            let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(false) })
            alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler(true) })
            present(alert, orElse: { completionHandler(false) })
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptTextInputPanelWithPrompt prompt: String,
            defaultText: String?,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping (String?) -> Void
        ) {
            let alert = UIAlertController(title: nil, message: prompt, preferredStyle: .alert)
            alert.addTextField { $0.text = defaultText }
            alert.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(nil) })
            alert.addAction(UIAlertAction(title: "OK", style: .default) { [weak alert] _ in
                completionHandler(alert?.textFields?.first?.text)
            })
            present(alert, orElse: { completionHandler(nil) })
        }

        private func openNewWindow(_ url: URL, in webView: WKWebView) {
            if SiteModel.isOwnSite(url) {
                webView.load(URLRequest(url: url))
                return
            }
            guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else {
                UIApplication.shared.open(url)
                return
            }
            let safari = SFSafariViewController(url: url)
            safari.preferredControlTintColor = UIColor(SymonTheme.green)
            safari.preferredBarTintColor = SymonTheme.bgUIColor
            present(safari, orElse: { UIApplication.shared.open(url) })
        }

        // MARK: Downloads -> share sheet (Export .md, images, stickers)

        func download(
            _ download: WKDownload,
            decideDestinationUsing response: URLResponse,
            suggestedFilename: String,
            completionHandler: @escaping (URL?) -> Void
        ) {
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent("downloads", isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let name = suggestedFilename.isEmpty ? "symoneural-download" : suggestedFilename
            let destination = dir.appendingPathComponent(name)
            try? FileManager.default.removeItem(at: destination)
            downloadDestinations[ObjectIdentifier(download)] = destination
            completionHandler(destination)
        }

        func downloadDidFinish(_ download: WKDownload) {
            guard let file = downloadDestinations.removeValue(forKey: ObjectIdentifier(download)) else { return }
            let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
            present(share, orElse: {})
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            downloadDestinations.removeValue(forKey: ObjectIdentifier(download))
        }

        // MARK: Presenting native UI over the page

        private func present(_ controller: UIViewController, orElse fallback: () -> Void) {
            guard let top = Self.topViewController() else {
                fallback()
                return
            }
            if let popover = controller.popoverPresentationController {
                // iPad: share sheets need an anchor.
                popover.sourceView = top.view
                popover.sourceRect = CGRect(x: top.view.bounds.midX, y: top.view.bounds.midY, width: 0, height: 0)
                popover.permittedArrowDirections = []
            }
            top.present(controller, animated: true)
        }

        private static func topViewController() -> UIViewController? {
            let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
            var top = scene?.windows.first { $0.isKeyWindow }?.rootViewController
                ?? scene?.windows.first?.rootViewController
            while let presented = top?.presentedViewController {
                top = presented
            }
            return top
        }
    }
}
