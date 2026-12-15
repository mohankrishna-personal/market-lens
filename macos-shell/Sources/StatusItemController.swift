import AppKit

/// The menu-bar item. It only shows what GET /api/native/menubar returns;
/// it never fetches prices itself and never keeps stale numbers on screen.
final class StatusItemController: NSObject {
    private let item: NSStatusItem
    private var timer: Timer?
    private var port: Int = 0
    private var token: String = ""
    private var session: URLSession
    private var requestSerial = 0

    var onOpen: (() -> Void)?
    var onSearch: (() -> Void)?
    var onNavigate: ((String) -> Void)?   // path, e.g. /company/INE002A01018
    var onQuit: (() -> Void)?

    private static let neutralTitle = "Market Lens"
    private static let pollInterval: TimeInterval = 60

    private let priceFormatter: NumberFormatter = {
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_IN")
        f.numberStyle = .decimal
        f.minimumFractionDigits = 2
        f.maximumFractionDigits = 2
        return f
    }()

    override init() {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 8
        config.timeoutIntervalForResource = 10
        config.connectionProxyDictionary = [:]
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: config)
        super.init()
        if let button = item.button {
            let size = NSFont.menuBarFont(ofSize: 0).pointSize
            button.font = NSFont.monospacedDigitSystemFont(ofSize: size, weight: .regular)
            button.toolTip = "Market Lens"
        }
        showNeutral(reason: nil)
    }

    /// Begin polling a freshly started backend.
    func start(port: Int, token: String) {
        self.port = port
        self.token = token
        timer?.invalidate()
        let t = Timer(timeInterval: StatusItemController.pollInterval, repeats: true) { [weak self] _ in
            self?.refresh()
        }
        t.tolerance = 5
        RunLoop.main.add(t, forMode: .common)
        timer = t
        refresh()
    }

    /// Backend gone: stop polling and drop any numbers.
    func stop() {
        timer?.invalidate()
        timer = nil
        port = 0
        token = ""
        requestSerial += 1
        showNeutral(reason: nil)
    }

    func remove() {
        timer?.invalidate()
        timer = nil
        NSStatusBar.system.removeStatusItem(item)
    }

    func refresh() {
        guard port > 0, let url = URL(string: "http://127.0.0.1:\(port)/api/native/menubar") else { return }
        requestSerial += 1
        let serial = requestSerial
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "X-ML-Token")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        session.dataTask(with: request) { [weak self] data, response, error in
            var payload: [String: Any]?
            if error == nil, let http = response as? HTTPURLResponse, http.statusCode == 200, let data = data {
                payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            }
            DispatchQueue.main.async {
                guard let self = self, serial == self.requestSerial else { return }
                if let payload = payload {
                    self.show(payload)
                } else {
                    self.showNeutral(reason: "Market data is not available right now")
                }
            }
        }.resume()
    }

    // MARK: - Rendering

    private func showNeutral(reason: String?) {
        item.button?.title = StatusItemController.neutralTitle
        let menu = NSMenu()
        if let reason = reason {
            let info = NSMenuItem(title: reason, action: nil, keyEquivalent: "")
            info.isEnabled = false
            menu.addItem(info)
            menu.addItem(.separator())
        }
        appendStandardItems(to: menu, searchEnabled: port > 0)
        item.menu = menu
    }

    private func show(_ payload: [String: Any]) {
        var title = (payload["title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if title.isEmpty { title = StatusItemController.neutralTitle }
        if title.count > 44 { title = String(title.prefix(43)) + "…" }
        item.button?.title = title

        let menu = NSMenu()
        var headerParts: [String] = []
        if let asOf = payload["as_of"] as? String, !asOf.isEmpty { headerParts.append("As of \(asOf)") }
        if let freshness = payload["freshness"] as? String, !freshness.isEmpty { headerParts.append(freshness) }
        if !headerParts.isEmpty {
            let header = NSMenuItem(title: headerParts.joined(separator: " · "), action: nil, keyEquivalent: "")
            header.isEnabled = false
            menu.addItem(header)
            menu.addItem(.separator())
        }

        let rows = (payload["items"] as? [[String: Any]]) ?? []
        // Optional hint from the backend: use the colour-blind-safe pair instead of green/red.
        let colorBlindSafe = (payload["colorblind"] as? Bool) ?? false
        let upColor = colorBlindSafe ? NSColor.systemBlue : NSColor.systemGreen
        let downColor = colorBlindSafe ? NSColor.systemOrange : NSColor.systemRed
        if rows.isEmpty {
            let empty = NSMenuItem(title: "No watchlist stocks yet", action: nil, keyEquivalent: "")
            empty.isEnabled = false
            menu.addItem(empty)
        } else {
            for row in rows.prefix(25) {
                let symbol = (row["symbol"] as? String) ?? (row["name"] as? String) ?? "—"
                let price = (row["price"] as? NSNumber).flatMap { priceFormatter.string(from: $0) } ?? "—"
                var change = "—"
                var changeColor = NSColor.secondaryLabelColor
                if let pct = (row["change_pct"] as? NSNumber)?.doubleValue, pct.isFinite {
                    let arrow = pct > 0 ? "▲" : (pct < 0 ? "▼" : "•")
                    change = String(format: "%@ %.2f%%", arrow, abs(pct))
                    // The arrows carry the meaning; colour is only a secondary cue.
                    changeColor = pct > 0 ? upColor : (pct < 0 ? downColor : NSColor.secondaryLabelColor)
                }
                let menuItem = NSMenuItem(title: "\(symbol)  \(price)  \(change)", action: nil, keyEquivalent: "")
                menuItem.attributedTitle = rowTitle(symbol: symbol, price: price, change: change, changeColor: changeColor)
                if let name = row["name"] as? String { menuItem.toolTip = name }
                if let isin = row["isin"] as? String, !isin.isEmpty {
                    menuItem.representedObject = "/company/\(isin)"
                    menuItem.target = self
                    menuItem.action = #selector(rowClicked(_:))
                } else {
                    menuItem.isEnabled = false
                }
                menu.addItem(menuItem)
            }
        }
        menu.addItem(.separator())
        appendStandardItems(to: menu, searchEnabled: true)
        item.menu = menu
    }

    private func rowTitle(symbol: String, price: String, change: String, changeColor: NSColor) -> NSAttributedString {
        let style = NSMutableParagraphStyle()
        style.tabStops = [
            NSTextTab(textAlignment: .right, location: 210),
            NSTextTab(textAlignment: .right, location: 290),
        ]
        let font = NSFont.monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        let text = NSMutableAttributedString(
            string: "\(symbol)\t\(price)\t",
            attributes: [.font: font, .paragraphStyle: style, .foregroundColor: NSColor.labelColor])
        text.append(NSAttributedString(
            string: change,
            attributes: [.font: font, .paragraphStyle: style, .foregroundColor: changeColor]))
        return text
    }

    private func appendStandardItems(to menu: NSMenu, searchEnabled: Bool) {
        let search = NSMenuItem(title: "Search…", action: searchEnabled ? #selector(searchClicked) : nil, keyEquivalent: "")
        search.target = self
        search.isEnabled = searchEnabled
        menu.addItem(search)

        let open = NSMenuItem(title: "Open Market Lens", action: #selector(openClicked), keyEquivalent: "")
        open.target = self
        menu.addItem(open)

        menu.addItem(.separator())
        let quit = NSMenuItem(title: "Quit Market Lens", action: #selector(quitClicked), keyEquivalent: "")
        quit.target = self
        menu.addItem(quit)
    }

    @objc private func rowClicked(_ sender: NSMenuItem) {
        if let path = sender.representedObject as? String { onNavigate?(path) }
    }

    @objc private func searchClicked() { onSearch?() }
    @objc private func openClicked() { onOpen?() }
    @objc private func quitClicked() { onQuit?() }
}
