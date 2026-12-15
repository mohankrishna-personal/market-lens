import AppKit

// Market Lens native shell: an AppKit app that starts the local Python backend,
// waits for it, and shows the web UI in a WKWebView. See docs/BLUEPRINT.md section 2.

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
