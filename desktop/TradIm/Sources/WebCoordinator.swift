import AppKit
import WebKit

/// Navigation + UI delegate for one environment's web view.
@MainActor
final class WebCoordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
    let profile: Profile
    private let origin: URL
    private weak var model: AppModel?

    init(profile: Profile, origin: URL, model: AppModel) {
        self.profile = profile
        self.origin = origin
        self.model = model
    }

    // MARK: Navigation

    /// The web view only ever shows this profile's local backend. Anything
    /// else opens in the default browser, so no other site's page runs where
    /// the API token is.
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = navigationAction.request.url else { return .cancel }
        if url.scheme == "about" || (url.host == origin.host && url.port == origin.port && url.scheme == origin.scheme) {
            return .allow
        }
        if navigationAction.targetFrame?.isMainFrame ?? true, ["http", "https", "mailto"].contains(url.scheme ?? "") {
            NSWorkspace.shared.open(url)
        }
        return .cancel
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        model?.setLoadError(nil, for: profile)
        model?.refresh(profile)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        report(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        report(error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    private func report(_ error: Error) {
        let nsError = error as NSError
        // Cancelled = superseded by another navigation (e.g. auth redirects).
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        if nsError.domain == "WebKitErrorDomain" && nsError.code == 102 { return }  // frame load interrupted
        model?.setLoadError(error.localizedDescription, for: profile)
    }

    // MARK: Windows and links

    /// `target="_blank"` links and window.open() go to the default browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, ["http", "https", "mailto"].contains(url.scheme ?? "") {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    // MARK: JavaScript panels — without these, window.confirm() silently returns false.

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async {
        _ = await runAlert(message: message, buttons: ["OK"], in: webView)
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async -> Bool {
        await runAlert(message: message, buttons: ["OK", "Cancel"], in: webView) == .alertFirstButtonReturn
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo) async -> String? {
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        field.stringValue = defaultText ?? ""
        let response = await runAlert(message: prompt, buttons: ["OK", "Cancel"], in: webView, accessory: field)
        return response == .alertFirstButtonReturn ? field.stringValue : nil
    }

    private func runAlert(message: String, buttons: [String], in webView: WKWebView,
                          accessory: NSView? = nil) async -> NSApplication.ModalResponse {
        let alert = NSAlert()
        alert.messageText = message
        buttons.forEach { alert.addButton(withTitle: $0) }
        alert.accessoryView = accessory
        guard let window = webView.window else { return alert.runModal() }
        return await withCheckedContinuation { continuation in
            alert.beginSheetModal(for: window) { continuation.resume(returning: $0) }
        }
    }
}
