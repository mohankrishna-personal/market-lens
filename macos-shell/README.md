# Market Lens Mac shell

A small native AppKit app (Swift, compiled with `swiftc`; no Xcode, no SwiftUI) that starts the
local Python backend, waits for it, and shows the web UI in a `WKWebView`. The contract it
implements is `docs/BLUEPRINT.md` section 2.

## Build

```bash
./scripts/build-macos.sh            # -> build/Market Lens.app (ad-hoc signed)
./scripts/build-macos.sh --install  # also replaces /Applications/Market Lens.app
```

## Files

| file | role |
|---|---|
| `Sources/main.swift` | entry point |
| `Sources/AppDelegate.swift` | window, menus, start/retry/quit flow, signal handling |
| `Sources/BackendProcess.swift` | port + token, `posix_spawn` in its own process group, group shutdown, `/health` polling |
| `Sources/WebController.swift` | `WKWebView`, token injection, JS ↔ Swift bridge, link policy, downloads, file pickers, print |
| `Sources/StatusItemController.swift` | menu-bar item fed by `GET /api/native/menubar` |
| `Sources/Notifier.swift` | notifications (UserNotifications, `osascript` fallback) |
| `Sources/StartupView.swift` | "Starting…" and error screens |
| `Sources/Support.swift` | paths, shell log, filename sanitising |
| `Info.plist.template` | bundle metadata; `MLProjectRoot` is filled in by the build script |
| `icon/make-icon.swift` | draws the app icon (CoreGraphics) |

## Behaviour worth knowing

- **Port:** `47819` when it is free, so the page's origin (and WebKit local storage) is the same on
  every launch; otherwise any free port. Always 127.0.0.1.
- **Quit:** ⌘Q, the menu-bar Quit item, an Apple-event quit, or SIGTERM/SIGINT/SIGHUP all take the same
  path: SIGTERM to the backend's process group, up to 3 s grace, then SIGKILL to the group.
  If the shell itself is force-killed, the backend's own parent watchdog (`ML_PARENT_PID`) ends it.
- **Closing the window** hides it; the Dock icon or the menu-bar item brings it back.
- **Links** to anything other than `http://127.0.0.1:<port>` open in the default browser.
- **Bridge callers** must be the main frame of the app's own origin; other frames are ignored.
- **Notifications:** macOS refuses UserNotifications for this ad-hoc-signed app on this Mac, so the
  shell falls back to `osascript` (the banner is then attributed to Script Editor). If macOS allows
  the app, a user's "Don't Allow" is respected and nothing is shown.
- **Native shortcuts** (not seen by the web UI): ⌘Q ⌘H ⌘M ⌘W ⌘R ⌘P ⌘, ⌘0 ⌘+ ⌘− ⌃⌘F and the Edit menu keys.
  Everything else (for example ⌘K) reaches the web UI.
- **Extras beyond the BLUEPRINT table:** bridge action `print` (macOS print sheet, includes Save as PDF);
  `saveFile` also accepts `{filename, text}`; `notify` may add `reason` when nothing was delivered;
  the menu-bar payload may include `colorblind: true` to switch up/down colours to blue/orange;
  "Settings…" (⌘,) sends `{type:"navigate", path:"/settings"}`.

## Developer knobs

Environment variables read by the shell (pass with `open --env NAME=value "Market Lens.app"`):

| variable | effect |
|---|---|
| `ML_SHELL_PROJECT_ROOT` | use this project root instead of `MLProjectRoot` from Info.plist |
| `ML_SHELL_STATIC_DIR` | serve this UI folder instead of the bundled `Resources/ui` |
| `ML_SHELL_SELFTEST=1` | one second after the UI loads, fire the `navigate` and `command-palette` events once |

Logs: `~/Library/Application Support/Market Lens/logs/shell.log` and `backend.log`
(the session token is never written to either by the shell).
