import AppKit
import UniformTypeIdentifiers
import WebKit

/// Hosts the UI in a WKWebView and implements the JavaScript ↔ Swift bridge
/// described in docs/BLUEPRINT.md section 2.
final class WebController: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate {
    let webView: WKWebView
    private let port: Int
    private let notifier: Notifier
    private weak var window: NSWindow?
    private var loadRetries = 0
    private var activeDownloads: [WKDownload] = []

    /// Called when the UI asks the shell to re-poll the menu-bar endpoint now.
    var onRefreshMenuBar: (() -> Void)?
    /// Called once each time the UI finishes loading.
    var onLoaded: (() -> Void)?
    /// Called when the page cannot be loaded even after retries.
    var onLoadFailure: ((String) -> Void)?

    private static let maxBridgeFileBytes = 100 * 1024 * 1024
    private static let zoomKey = "MLPageZoom"

    init(port: Int, token: String, version: String, notifier: Notifier, window: NSWindow) {
        self.port = port
        self.notifier = notifier
        self.window = window

        let config = WKWebViewConfiguration()
        let controller = WKUserContentController()
        let boot: [String: Any] = ["token": token, "native": true, "version": version]
        let bootJSON = (try? JSONSerialization.data(withJSONObject: boot)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        controller.addUserScript(WKUserScript(
            source: "window.__MARKET_LENS__ = Object.freeze(\(bootJSON));",
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true))
        config.userContentController = controller
        config.websiteDataStore = .default()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")
        config.preferences.javaScriptCanOpenWindowsAutomatically = true

        webView = WKWebView(frame: .zero, configuration: config)
        super.init()

        controller.add(self, name: "native")
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")  // no white flash before the UI paints
        if #available(macOS 13.3, *) {
            webView.isInspectable = true
        }
        let savedZoom = UserDefaults.standard.double(forKey: WebController.zoomKey)
        if savedZoom >= 0.5 && savedZoom <= 3.0 {
            webView.pageZoom = CGFloat(savedZoom)
        }
    }

    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    func load() {
        var request = URLRequest(url: baseURL)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        webView.load(request)
    }

    func reload() {
        if webView.url == nil { load() } else { webView.reloadFromOrigin() }
    }

    func teardown() {
        webView.stopLoading()
        webView.navigationDelegate = nil
        webView.uiDelegate = nil
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "native")
        webView.removeFromSuperview()
    }

    // MARK: - Zoom

    func setZoom(_ value: CGFloat) {
        let clamped = min(max(value, 0.5), 3.0)
        webView.pageZoom = clamped
        UserDefaults.standard.set(Double(clamped), forKey: WebController.zoomKey)
    }

    func zoomIn() { setZoom(webView.pageZoom + 0.1) }
    func zoomOut() { setZoom(webView.pageZoom - 0.1) }
    func zoomReset() { setZoom(1.0) }

    // MARK: - Print

    /// Shows the standard macOS print sheet for the current page (also offers "Save as PDF").
    func printPage() {
        guard let window = window else { return }
        let info = (NSPrintInfo.shared.copy() as? NSPrintInfo) ?? NSPrintInfo()
        info.horizontalPagination = .fit
        info.verticalPagination = .automatic
        info.topMargin = 36
        info.bottomMargin = 36
        info.leftMargin = 36
        info.rightMargin = 36
        let operation = webView.printOperation(with: info)
        operation.showsPrintPanel = true
        operation.showsProgressPanel = true
        operation.view?.frame = webView.bounds  // WebKit's print view needs a real frame
        operation.runModal(for: window, delegate: nil, didRun: nil, contextInfo: nil)
    }

    // MARK: - Swift → JS

    /// Fire `window.__mlNativeEvent({...})` in the page.
    func sendEvent(_ event: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: event),
              let json = String(data: data, encoding: .utf8) else { return }
        webView.evaluateJavaScript("window.__mlNativeEvent && window.__mlNativeEvent(\(json));", completionHandler: nil)
    }

    private func reply(_ id: Any, ok: Bool, result: [String: Any]? = nil, error: String? = nil) {
        var envelope: [String: Any] = ["ok": ok]
        if let result = result { envelope["result"] = result }
        if let error = error { envelope["error"] = error }
        guard JSONSerialization.isValidJSONObject([id, envelope]),
              let data = try? JSONSerialization.data(withJSONObject: [id, envelope]),
              let json = String(data: data, encoding: .utf8) else { return }
        DispatchQueue.main.async { [weak self] in
            self?.webView.evaluateJavaScript(
                "window.__mlNativeReply && window.__mlNativeReply.apply(null, \(json));", completionHandler: nil)
        }
    }

    // MARK: - URL policy

    private func isInternal(_ url: URL) -> Bool {
        guard let scheme = url.scheme?.lowercased() else { return false }
        if scheme == "about" || scheme == "blob" { return true }
        return scheme == "http" && url.host == "127.0.0.1" && url.port == port
    }

    private func openExternally(_ url: URL) {
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" || scheme == "mailto" else {
            Log.write("blocked navigation to non-web URL scheme: \(url.scheme ?? "?")")
            return
        }
        NSWorkspace.shared.open(url)
    }

    // MARK: - JS → Swift bridge

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        // Only our own page, in the main frame, may use the bridge.
        let origin = message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame, origin.host == "127.0.0.1", origin.port == port else {
            Log.write("bridge: ignored message from \(origin.host):\(origin.port)")
            return
        }
        guard let body = message.body as? [String: Any], let action = body["action"] as? String else {
            Log.write("bridge: malformed message")
            return
        }
        let id: Any = body["id"] ?? NSNull()
        let payload = body["payload"] as? [String: Any] ?? [:]

        switch action {
        case "notify": handleNotify(id: id, payload: payload)
        case "share": handleShare(id: id, payload: payload)
        case "saveFile": handleSaveFile(id: id, payload: payload)
        case "openFile": handleOpenFile(id: id, payload: payload)
        case "openExternal": handleOpenExternal(id: id, payload: payload)
        case "refreshMenuBar":
            onRefreshMenuBar?()
            reply(id, ok: true, result: [:])
        case "print":
            printPage()
            reply(id, ok: true, result: [:])
        default:
            reply(id, ok: false, error: "Unknown native action: \(action)")
        }
    }

    private func handleNotify(id: Any, payload: [String: Any]) {
        let title = (payload["title"] as? String) ?? "Market Lens"
        let body = (payload["body"] as? String) ?? ""
        let subtitle = payload["subtitle"] as? String
        notifier.notify(title: title, body: body, subtitle: subtitle) { [weak self] outcome in
            var result: [String: Any] = ["delivered": outcome.delivered, "via": outcome.via]
            if let reason = outcome.reason { result["reason"] = reason }
            self?.reply(id, ok: true, result: result)
        }
    }

    private func handleShare(id: Any, payload: [String: Any]) {
        var items: [Any] = []
        if let base64 = payload["base64"] as? String {
            guard let data = Data(base64Encoded: base64, options: .ignoreUnknownCharacters) else {
                reply(id, ok: false, error: "The file to share could not be decoded.")
                return
            }
            let name = sanitizedFilename(payload["filename"] as? String, fallback: "Market Lens export")
            let folder = Paths.shareTemp.appendingPathComponent(UUID().uuidString, isDirectory: true)
            do {
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                let fileURL = folder.appendingPathComponent(name)
                try data.write(to: fileURL, options: .atomic)
                items.append(fileURL)
            } catch {
                reply(id, ok: false, error: "Could not prepare the file to share: \(error.localizedDescription)")
                return
            }
        }
        if let text = payload["text"] as? String, !text.isEmpty { items.append(text) }
        if let urlString = payload["url"] as? String, let url = URL(string: urlString),
           let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" {
            items.append(url)
        }
        guard !items.isEmpty else {
            reply(id, ok: false, error: "Nothing to share.")
            return
        }
        // Anchor the picker at the mouse if it is over the web view, else top-centre.
        var anchor = NSRect(x: webView.bounds.midX - 1, y: webView.bounds.maxY - 60, width: 2, height: 2)
        if let win = webView.window {
            let point = webView.convert(win.mouseLocationOutsideOfEventStream, from: nil)
            if webView.bounds.contains(point) {
                anchor = NSRect(x: point.x - 1, y: point.y - 1, width: 2, height: 2)
            }
        }
        let picker = NSSharingServicePicker(items: items)
        picker.show(relativeTo: anchor, of: webView, preferredEdge: .minY)
        reply(id, ok: true, result: [:])
    }

    private func handleSaveFile(id: Any, payload: [String: Any]) {
        let data: Data
        if let base64 = payload["base64"] as? String {
            guard let decoded = Data(base64Encoded: base64, options: .ignoreUnknownCharacters) else {
                reply(id, ok: false, error: "The file could not be decoded.")
                return
            }
            data = decoded
        } else if let text = payload["text"] as? String {
            data = Data(text.utf8)
        } else {
            reply(id, ok: false, error: "No file content was provided.")
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = sanitizedFilename(payload["filename"] as? String, fallback: "Market Lens export")
        panel.canCreateDirectories = true
        let finish: (NSApplication.ModalResponse) -> Void = { [weak self] response in
            guard response == .OK, let url = panel.url else {
                self?.reply(id, ok: true, result: ["saved": false])
                return
            }
            do {
                try data.write(to: url, options: .atomic)
                self?.reply(id, ok: true, result: ["saved": true, "path": url.path])
            } catch {
                self?.reply(id, ok: false, error: "Could not save the file: \(error.localizedDescription)")
            }
        }
        if let window = window, window.isVisible {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            panel.begin(completionHandler: finish)
        }
    }

    private func handleOpenFile(id: Any, payload: [String: Any]) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        if let extensions = payload["extensions"] as? [String] {
            let types = extensions
                .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ". ")).lowercased() }
                .compactMap { UTType(filenameExtension: $0) }
            if !types.isEmpty { panel.allowedContentTypes = types }
        }
        let finish: (NSApplication.ModalResponse) -> Void = { [weak self] response in
            guard response == .OK, let url = panel.url else {
                self?.reply(id, ok: true, result: ["cancelled": true])
                return
            }
            DispatchQueue.global(qos: .userInitiated).async {
                do {
                    let attrs = try FileManager.default.attributesOfItem(atPath: url.path)
                    let size = (attrs[.size] as? NSNumber)?.intValue ?? 0
                    if size > WebController.maxBridgeFileBytes {
                        self?.reply(id, ok: false, error: "That file is larger than 100 MB and cannot be opened this way.")
                        return
                    }
                    let data = try Data(contentsOf: url)
                    self?.reply(id, ok: true, result: [
                        "cancelled": false,
                        "name": url.lastPathComponent,
                        "base64": data.base64EncodedString(),
                    ])
                } catch {
                    self?.reply(id, ok: false, error: "Could not read the file: \(error.localizedDescription)")
                }
            }
        }
        if let window = window, window.isVisible {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            panel.begin(completionHandler: finish)
        }
    }

    private func handleOpenExternal(id: Any, payload: [String: Any]) {
        guard let raw = payload["url"] as? String, let url = URL(string: raw),
              let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else {
            reply(id, ok: false, error: "Only http and https links can be opened.")
            return
        }
        NSWorkspace.shared.open(url)
        reply(id, ok: true, result: [:])
    }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if isInternal(url) {
            if navigationAction.shouldPerformDownload {
                decisionHandler(.download)
            } else {
                decisionHandler(.allow)
            }
            return
        }
        // Anything outside our own origin never loads inside the app.
        let isMainFrame = navigationAction.targetFrame?.isMainFrame ?? true
        if isMainFrame || navigationAction.navigationType == .linkActivated {
            openExternally(url)
        } else {
            Log.write("blocked embedded external content from host \(url.host ?? "?")")
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disposition = http.value(forHTTPHeaderField: "Content-Disposition"),
           disposition.lowercased().contains("attachment") {
            decisionHandler(.download)
            return
        }
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
        activeDownloads.append(download)
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
        activeDownloads.append(download)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loadRetries = 0
        Log.write("ui loaded: \(webView.url?.path ?? "/")")
        webView.window?.makeFirstResponder(webView)
        onLoaded?()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        if nsError.domain == "WebKitErrorDomain" && (nsError.code == 102 || nsError.code == 101) { return }  // policy change (download / external)
        Log.write("ui load failed: \(nsError.domain) \(nsError.code) \(nsError.localizedDescription)")
        if loadRetries < 5 {
            loadRetries += 1
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in self?.load() }
        } else {
            onLoadFailure?("The app window could not load its interface: \(nsError.localizedDescription)")
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        Log.write("ui navigation failed: \(nsError.domain) \(nsError.code) \(nsError.localizedDescription)")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        Log.write("web content process terminated; reloading")
        load()
    }

    // MARK: - WKUIDelegate

    // window.open() and target="_blank": our own pages stay in this view; everything else goes to the browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isInternal(url) {
                if url.scheme?.lowercased() == "http" { webView.load(navigationAction.request) }
            } else {
                openExternally(url)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = "Market Lens"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        present(alert) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Market Lens"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        present(alert) { response in completionHandler(response == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Market Lens"
        alert.informativeText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        present(alert) { response in
            completionHandler(response == .alertFirstButtonReturn ? field.stringValue : nil)
        }
    }

    // <input type="file">
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        let finish: (NSApplication.ModalResponse) -> Void = { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
        if let window = window, window.isVisible {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            panel.begin(completionHandler: finish)
        }
    }

    private func present(_ alert: NSAlert, completion: @escaping (NSApplication.ModalResponse) -> Void) {
        if let window = window, window.isVisible {
            alert.beginSheetModal(for: window, completionHandler: completion)
        } else {
            completion(alert.runModal())
        }
    }

    // MARK: - WKDownloadDelegate (links with a download attribute, attachments)

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = sanitizedFilename(suggestedFilename, fallback: "Market Lens download")
        panel.canCreateDirectories = true
        let finish: (NSApplication.ModalResponse) -> Void = { response in
            guard response == .OK, let url = panel.url else {
                completionHandler(nil)
                return
            }
            // WKDownload refuses to overwrite; the Save panel has already asked the user.
            try? FileManager.default.removeItem(at: url)
            completionHandler(url)
        }
        if let window = window, window.isVisible {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            panel.begin(completionHandler: finish)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        activeDownloads.removeAll { $0 === download }
        Log.write("download finished")
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        activeDownloads.removeAll { $0 === download }
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        Log.write("download failed: \(nsError.localizedDescription)")
        let alert = NSAlert()
        alert.messageText = "The download could not be saved"
        alert.informativeText = nsError.localizedDescription
        alert.addButton(withTitle: "OK")
        present(alert) { _ in }
    }
}
