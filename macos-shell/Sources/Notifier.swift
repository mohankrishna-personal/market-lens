import AppKit
import UserNotifications

/// Native notifications. Uses UNUserNotificationCenter; if macOS refuses the
/// ad-hoc-signed app, falls back to `osascript display notification`.
/// A user's explicit "Don't Allow" is respected (no fallback).
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    private let systemRefusedKey = "MLNotificationsSystemRefused"
    private var refusedThisSession = false
    /// Called with an in-app path (e.g. /alerts) when a notification is clicked.
    var onOpenPath: ((String) -> Void)?

    struct Outcome {
        let delivered: Bool
        let via: String      // "usernotifications" | "osascript" | "none"
        let reason: String?
    }

    func install() {
        guard Bundle.main.bundleIdentifier != nil else { return }
        UNUserNotificationCenter.current().delegate = self
    }

    func notify(title: String, body: String, subtitle: String?, path: String? = nil, completion: @escaping (Outcome) -> Void) {
        let finish: (Outcome) -> Void = { outcome in
            DispatchQueue.main.async { completion(outcome) }
        }
        guard Bundle.main.bundleIdentifier != nil, !refusedThisSession else {
            runAppleScript(title: title, body: body, subtitle: subtitle, completion: finish)
            return
        }
        let center = UNUserNotificationCenter.current()
        center.getNotificationSettings { [weak self] settings in
            guard let self = self else { return }
            switch settings.authorizationStatus {
            case .authorized, .provisional:
                self.post(center: center, title: title, body: body, subtitle: subtitle, path: path, completion: finish)
            case .notDetermined:
                center.requestAuthorization(options: [.alert, .sound]) { granted, error in
                    if granted {
                        UserDefaults.standard.set(false, forKey: self.systemRefusedKey)
                        self.post(center: center, title: title, body: body, subtitle: subtitle, path: path, completion: finish)
                    } else if let error = error {
                        // macOS refused the app itself (typical for some ad-hoc-signed builds).
                        Log.write("notifications: system refused authorization (\(error.localizedDescription)); using osascript")
                        UserDefaults.standard.set(true, forKey: self.systemRefusedKey)
                        self.refusedThisSession = true
                        self.runAppleScript(title: title, body: body, subtitle: subtitle, completion: finish)
                    } else {
                        // No error: either the user chose "Don't Allow" or has not answered yet.
                        center.getNotificationSettings { after in
                            if after.authorizationStatus == .denied {
                                Log.write("notifications: user chose not to allow them")
                                finish(Outcome(delivered: false, via: "none",
                                               reason: "Notifications are turned off for Market Lens in System Settings."))
                            } else {
                                self.runAppleScript(title: title, body: body, subtitle: subtitle, completion: finish)
                            }
                        }
                    }
                }
            default:  // .denied
                if UserDefaults.standard.bool(forKey: self.systemRefusedKey) {
                    self.runAppleScript(title: title, body: body, subtitle: subtitle, completion: finish)
                } else {
                    finish(Outcome(delivered: false, via: "none",
                                   reason: "Notifications are turned off for Market Lens in System Settings."))
                }
            }
        }
    }

    private func post(center: UNUserNotificationCenter, title: String, body: String, subtitle: String?, path: String? = nil,
                      completion: @escaping (Outcome) -> Void) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        if let path = path, path.hasPrefix("/") { content.userInfo = ["path": path] }
        if let subtitle = subtitle, !subtitle.isEmpty { content.subtitle = subtitle }
        content.sound = .default
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        center.add(request) { [weak self] error in
            if let error = error {
                Log.write("notifications: add failed (\(error.localizedDescription)); using osascript")
                self?.runAppleScript(title: title, body: body, subtitle: subtitle, completion: completion)
            } else {
                completion(Outcome(delivered: true, via: "usernotifications", reason: nil))
            }
        }
    }

    /// Text is passed as arguments (never spliced into the script), so quotes cannot break out.
    private func runAppleScript(title: String, body: String, subtitle: String?, completion: @escaping (Outcome) -> Void) {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        process.arguments = [
            "-e", "on run argv",
            "-e", "if (item 3 of argv) is \"\" then",
            "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
            "-e", "else",
            "-e", "display notification (item 2 of argv) with title (item 1 of argv) subtitle (item 3 of argv)",
            "-e", "end if",
            "-e", "end run",
            title, body, subtitle ?? "",
        ]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.terminationHandler = { finished in
            let ok = finished.terminationStatus == 0
            completion(Outcome(delivered: ok, via: ok ? "osascript" : "none",
                               reason: ok ? nil : "The fallback notification could not be shown."))
        }
        do {
            try process.run()
        } catch {
            completion(Outcome(delivered: false, via: "none", reason: error.localizedDescription))
        }
    }

    // Show banners even while Market Lens is the frontmost app.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list, .sound])
    }

    // Clicking a notification brings the app forward.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let path = response.notification.request.content.userInfo["path"] as? String
        DispatchQueue.main.async { [weak self] in
            (NSApp.delegate as? AppDelegate)?.showMainWindow()
            if let path = path, path.hasPrefix("/") { self?.onOpenPath?(path) }
            completionHandler()
        }
    }
}
