import AppKit
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private var window: NSWindow!
    private var container: NSView!
    private var startupView: StartupView!
    private var backend: BackendProcess?
    private var web: WebController?
    private var poller: HealthPoller?
    private var statusItem: StatusItemController!
    private let notifier = Notifier()
    private var signalSources: [DispatchSourceSignal] = []
    private var launchGeneration = 0
    private var uiReady = false
    private var terminating = false

    private var appVersion: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "0.0.0"
    }

    // MARK: - Launch

    func applicationDidFinishLaunching(_ notification: Notification) {
        Paths.ensureDirectories()
        Paths.rotateIfLarge(Paths.shellLog, limitBytes: 5 * 1024 * 1024)
        try? FileManager.default.removeItem(at: Paths.shareTemp)
        Log.write("shell \(appVersion) launching (pid \(getpid()))")

        notifier.install()
        buildMenus()
        buildWindow()
        buildStatusItem()
        installSignalHandlers()
        startBackend()

        NSApp.activate(ignoringOtherApps: true)
    }

    private func buildWindow() {
        // First launch: about 90% of the screen, within sensible limits. Later launches reuse the saved frame.
        let visible = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let width = max(1100, min(1560, floor(visible.width * 0.9)))
        let height = max(700, min(1000, floor(visible.height * 0.9)))
        let frame = NSRect(x: 0, y: 0, width: width, height: height)
        window = NSWindow(contentRect: frame,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Market Lens"
        window.minSize = NSSize(width: 1100, height: 700)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.tabbingMode = .disallowed
        window.center()
        window.setFrameAutosaveName("MarketLensMainWindow")

        container = NSView(frame: frame)
        container.autoresizingMask = [.width, .height]
        window.contentView = container

        startupView = StartupView(frame: container.bounds)
        startupView.onRetry = { [weak self] in self?.startBackend() }
        startupView.onQuit = { NSApp.terminate(nil) }
        container.addSubview(startupView)
        window.makeKeyAndOrderFront(nil)
    }

    private func buildStatusItem() {
        statusItem = StatusItemController()
        statusItem.onOpen = { [weak self] in self?.showMainWindow() }
        statusItem.onQuit = { NSApp.terminate(nil) }
        statusItem.onSearch = { [weak self] in
            self?.showMainWindow()
            self?.web?.sendEvent(["type": "command-palette"])
        }
        statusItem.onNavigate = { [weak self] path in
            self?.showMainWindow()
            self?.web?.sendEvent(["type": "navigate", "path": path])
        }
        statusItem.notifier = notifier
        notifier.onOpenPath = { [weak self] path in
            self?.web?.sendEvent(["type": "navigate", "path": path])
        }
    }

    /// SIGTERM / SIGINT / SIGHUP take the same clean exit path as ⌘Q.
    private func installSignalHandlers() {
        for sig in [SIGTERM, SIGINT, SIGHUP] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            source.setEventHandler {
                Log.write("received signal \(sig); quitting")
                NSApp.terminate(nil)
            }
            source.resume()
            signalSources.append(source)
        }
    }

    // MARK: - Backend lifecycle

    private func projectRoot() -> String? {
        if let override = ProcessInfo.processInfo.environment["ML_SHELL_PROJECT_ROOT"], !override.isEmpty {
            return override
        }
        let value = Bundle.main.object(forInfoDictionaryKey: "MLProjectRoot") as? String
        return (value?.isEmpty ?? true) ? nil : value
    }

    private func staticDir() -> String {
        if let override = ProcessInfo.processInfo.environment["ML_SHELL_STATIC_DIR"], !override.isEmpty {
            return override
        }
        return (Bundle.main.resourceURL ?? Bundle.main.bundleURL).appendingPathComponent("ui", isDirectory: true).path
    }

    private func startBackend(attempt: Int = 1) {
        launchGeneration += 1
        let generation = launchGeneration
        uiReady = false

        poller?.cancel()
        poller = nil
        statusItem.stop()
        tearDownWeb()
        if let old = backend {
            old.onExit = nil
            old.stop()
            backend = nil
        }
        showStartup()

        guard let root = projectRoot() else {
            fail("This copy of Market Lens does not know where its project folder is.\n"
                 + "Run scripts/build-macos.sh --install from the project folder to rebuild it.")
            return
        }
        let ui = staticDir()
        guard FileManager.default.fileExists(atPath: (ui as NSString).appendingPathComponent("index.html")) else {
            fail("The app's interface files are missing from the app bundle.\n"
                 + "Run scripts/build-macos.sh --install from the project folder to rebuild it.")
            return
        }

        let process = BackendProcess(projectRoot: root, staticDir: ui)
        process.onExit = { [weak self] code in
            guard let self = self, generation == self.launchGeneration, !self.terminating else { return }
            self.poller?.cancel()
            self.poller = nil
            self.statusItem.stop()
            self.tearDownWeb()
            self.backend = nil
            let how = code < 0 ? "was stopped by signal \(-code)" : "exited with code \(code)"
            self.fail(self.uiReady
                      ? "The data engine stopped unexpectedly (it \(how))."
                      : "The data engine \(how) before it was ready.")
        }
        do {
            try process.start()
        } catch {
            fail(String(describing: error))
            return
        }
        backend = process
        if attempt == 1 {
            // The first launch after an install sometimes stalls before Python starts (uv is waiting on macOS and
            // does nothing; a second start is quick). If no Python process exists after 40 s, start once more.
            DispatchQueue.main.asyncAfter(deadline: .now() + 40) { [weak self, weak process] in
                guard let self = self, let process = process, generation == self.launchGeneration, !self.terminating,
                      self.poller != nil, process.isRunning, !BackendProcess.hasChild(process.pid) else { return }
                Log.write("backend pid=\(process.pid) has not started Python after 40 s; starting it once more")
                self.startBackend(attempt: 2)
            }
        }

        let health = HealthPoller()
        poller = health
        health.wait(port: process.port, token: process.token, timeout: 300,   // generous: the first launch after an update may migrate data
                    stillRunning: { [weak process] in process?.isRunning ?? false },
                    completion: { [weak self] problem in
            guard let self = self, generation == self.launchGeneration, !self.terminating else { return }
            self.poller = nil
            if let problem = problem {
                if let running = self.backend {
                    running.onExit = nil
                    running.stop()
                    self.backend = nil
                }
                self.fail(problem)
            } else {
                Log.write("backend healthy on port \(process.port)")
                self.showWeb(port: process.port, token: process.token)
            }
        })
    }

    private func showStartup() {
        startupView.showStarting()
        if startupView.superview == nil {
            startupView.frame = container.bounds
            container.addSubview(startupView)
        }
    }

    private func fail(_ message: String) {
        Log.write("startup problem: \(message.replacingOccurrences(of: "\n", with: " | "))")
        if startupView.superview == nil {
            startupView.frame = container.bounds
            container.addSubview(startupView)
        }
        startupView.showError(message, logURL: Paths.backendLog)
        showMainWindow()
    }

    private func showWeb(port: Int, token: String) {
        let controller = WebController(port: port, token: token, version: appVersion, notifier: notifier, window: window)
        controller.onRefreshMenuBar = { [weak self] in self?.statusItem.refresh() }
        controller.onLoadFailure = { [weak self] message in
            guard let self = self else { return }
            self.tearDownWeb()
            self.fail(message)
        }
        // The startup view stays on top until the UI has loaded (or 4 s pass), so there is no blank flash.
        let reveal: () -> Void = { [weak self, weak controller] in
            guard let self = self, let controller = controller, self.web === controller else { return }
            if self.startupView.superview != nil {
                self.startupView.removeFromSuperview()
                self.window.makeFirstResponder(controller.webView)
            }
        }
        var selfTestDone = false
        controller.onLoaded = { [weak self, weak controller] in
            reveal()
            // Developer self-test: fire both shell → UI events once (see macos-shell/README.md).
            if !selfTestDone, ProcessInfo.processInfo.environment["ML_SHELL_SELFTEST"] == "1" {
                selfTestDone = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
                    guard let self = self, let controller = controller, self.web === controller else { return }
                    controller.sendEvent(["type": "navigate", "path": "/company/SELFTEST"])
                    controller.sendEvent(["type": "command-palette"])
                }
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 4.0, execute: reveal)

        controller.webView.frame = container.bounds
        container.addSubview(controller.webView, positioned: .below, relativeTo: startupView)
        web = controller
        controller.load()
        uiReady = true
        statusItem.start(port: port, token: token)
    }

    private func tearDownWeb() {
        web?.teardown()
        web = nil
    }

    // MARK: - Window behaviour

    func showMainWindow() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow()
        return true
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    // MARK: - Quit

    func applicationWillTerminate(_ notification: Notification) {
        terminating = true
        Log.write("shell quitting")
        poller?.cancel()
        statusItem?.remove()
        if let process = backend {
            process.onExit = nil
            process.stop()
        }
        backend = nil
        try? FileManager.default.removeItem(at: Paths.shareTemp)
        Log.write("shell quit complete")
        Log.flush()
    }

    // MARK: - Menus

    private func buildMenus() {
        let main = NSMenu()

        // App
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Market Lens", action: #selector(showAbout), keyEquivalent: "").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Settings…", action: #selector(openSettings), keyEquivalent: ",").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide Market Lens", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = appMenu.addItem(withTitle: "Hide Others", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(withTitle: "Show All", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Market Lens", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)

        // Edit (required for copy/paste in the web view's text fields)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        let pastePlain = edit.addItem(withTitle: "Paste and Match Style", action: #selector(NSTextView.pasteAsPlainText(_:)), keyEquivalent: "v")
        pastePlain.keyEquivalentModifierMask = [.command, .option, .shift]
        edit.addItem(withTitle: "Delete", action: #selector(NSText.delete(_:)), keyEquivalent: "")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)

        // View
        let viewItem = NSMenuItem()
        let view = NSMenu(title: "View")
        view.addItem(withTitle: "Reload", action: #selector(reloadUI), keyEquivalent: "r").target = self
        view.addItem(withTitle: "Print…", action: #selector(printUI), keyEquivalent: "p").target = self
        view.addItem(.separator())
        view.addItem(withTitle: "Actual Size", action: #selector(zoomReset), keyEquivalent: "0").target = self
        view.addItem(withTitle: "Zoom In", action: #selector(zoomIn), keyEquivalent: "+").target = self
        view.addItem(withTitle: "Zoom Out", action: #selector(zoomOut), keyEquivalent: "-").target = self
        view.addItem(.separator())
        let fullScreen = view.addItem(withTitle: "Toggle Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        fullScreen.keyEquivalentModifierMask = [.command, .control]
        viewItem.submenu = view
        main.addItem(viewItem)

        // Window
        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windowMenu.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenu.addItem(.separator())
        windowMenu.addItem(withTitle: "Market Lens", action: #selector(showMainWindowFromMenu), keyEquivalent: "").target = self
        windowItem.submenu = windowMenu
        main.addItem(windowItem)
        NSApp.windowsMenu = windowMenu

        // Help
        let helpItem = NSMenuItem()
        let help = NSMenu(title: "Help")
        help.addItem(withTitle: "Show Logs in Finder", action: #selector(showLogs), keyEquivalent: "").target = self
        help.addItem(withTitle: "Show Data Folder in Finder", action: #selector(showDataFolder), keyEquivalent: "").target = self
        help.addItem(withTitle: "Show Project Folder in Finder", action: #selector(showProjectFolder), keyEquivalent: "").target = self
        helpItem.submenu = help
        main.addItem(helpItem)
        NSApp.helpMenu = help

        NSApp.mainMenu = main
    }

    @objc private func showAbout() {
        let credits = NSAttributedString(
            string: "Local-first Indian equity research.\nFor education and research only. Not investment advice.",
            attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor])
        NSApp.orderFrontStandardAboutPanel(options: [.credits: credits])
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func reloadUI() {
        if let web = web {
            web.reload()
        } else if backend == nil {
            startBackend()
        }
    }

    @objc private func printUI() { web?.printPage() }

    @objc private func openSettings() {
        showMainWindow()
        web?.sendEvent(["type": "navigate", "path": "/settings"])
    }

    @objc private func zoomIn() { web?.zoomIn() }
    @objc private func zoomOut() { web?.zoomOut() }
    @objc private func zoomReset() { web?.zoomReset() }
    @objc private func showMainWindowFromMenu() { showMainWindow() }

    @objc private func showLogs() {
        Paths.ensureDirectories()
        NSWorkspace.shared.open(Paths.logs)
    }

    @objc private func showDataFolder() {
        Paths.ensureDirectories()
        NSWorkspace.shared.open(Paths.appSupport)
    }

    @objc private func showProjectFolder() {
        if let root = projectRoot() {
            NSWorkspace.shared.open(URL(fileURLWithPath: root, isDirectory: true))
        }
    }
}
