import Foundation

/// Fixed locations under ~/Library/Application Support/Market Lens/.
enum Paths {
    static let appSupport: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("Market Lens", isDirectory: true)
    }()
    static let logs = appSupport.appendingPathComponent("logs", isDirectory: true)
    static let backendLog = logs.appendingPathComponent("backend.log")
    static let shellLog = logs.appendingPathComponent("shell.log")
    static let shareTemp = FileManager.default.temporaryDirectory
        .appendingPathComponent("MarketLensShare", isDirectory: true)

    static func ensureDirectories() {
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
    }

    /// Keep one previous copy when a log grows past `limitBytes`.
    static func rotateIfLarge(_ url: URL, limitBytes: Int) {
        let fm = FileManager.default
        guard let attrs = try? fm.attributesOfItem(atPath: url.path),
              let size = attrs[.size] as? NSNumber, size.intValue > limitBytes else { return }
        let old = url.appendingPathExtension("1")
        try? fm.removeItem(at: old)
        try? fm.moveItem(at: url, to: old)
    }
}

/// Append-only shell log. The session token is never written here.
enum Log {
    private static let queue = DispatchQueue(label: "local.marketlens.shell.log")
    private static let formatter: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        f.timeZone = TimeZone(identifier: "Asia/Kolkata") ?? .current
        return f
    }()

    /// Current time as an ISO-8601 string in IST (used by both logs).
    static func stamp() -> String {
        formatter.string(from: Date())
    }

    static func write(_ message: String) {
        let stamp = formatter.string(from: Date())
        queue.async {
            let line = "\(stamp) \(message)\n"
            guard let data = line.data(using: .utf8) else { return }
            Paths.ensureDirectories()
            if let handle = try? FileHandle(forWritingTo: Paths.shellLog) {
                handle.seekToEndOfFile()
                handle.write(data)
                try? handle.close()
            } else {
                try? data.write(to: Paths.shellLog)
            }
        }
    }

    /// Block until queued lines are on disk (used just before the process exits).
    static func flush() {
        queue.sync {}
    }
}

/// Keeps only the last path component so a filename from the web UI cannot escape a folder.
func sanitizedFilename(_ raw: String?, fallback: String) -> String {
    let trimmed = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let last = (trimmed as NSString).lastPathComponent
    let cleaned = last.replacingOccurrences(of: ":", with: "-")
    if cleaned.isEmpty || cleaned == "." || cleaned == ".." || cleaned == "/" { return fallback }
    return cleaned
}
