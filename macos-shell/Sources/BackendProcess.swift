import Darwin
import Foundation
import Security

/// Owns the Python backend: picks the port and token, spawns it in its own
/// process group, watches for exit, and tears the whole group down on quit.
final class BackendProcess {
    struct LaunchError: Error, CustomStringConvertible {
        let description: String
    }

    let projectRoot: String
    let staticDir: String

    private(set) var port: Int = 0
    private(set) var token: String = ""
    private(set) var pid: pid_t = 0
    private(set) var hasExited = false
    private(set) var exitCode: Int32 = 0

    /// Called on the main queue when the backend leader process exits on its own.
    var onExit: ((Int32) -> Void)?

    private var exitSource: DispatchSourceProcess?
    private var stopping = false

    init(projectRoot: String, staticDir: String) {
        self.projectRoot = projectRoot
        self.staticDir = staticDir
    }

    var isRunning: Bool { pid > 0 && !hasExited }

    // MARK: - Helpers

    static func findUV() -> String? {
        let home = NSHomeDirectory()
        let candidates = [
            "/opt/homebrew/bin/uv",
            "/usr/local/bin/uv",
            "\(home)/.local/bin/uv",
        ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    /// Tried first so the UI's origin (and with it WebKit's local storage) stays the same
    /// between launches. If it is busy, any free port is used instead.
    static let preferredPort = 47819

    /// True when `pid` has at least one child process (uv starts Python as its child).
    static func hasChild(_ pid: pid_t) -> Bool {
        guard pid > 0 else { return false }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        task.arguments = ["-P", String(pid)]
        task.standardOutput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        do {
            try task.run()
            task.waitUntilExit()
            return task.terminationStatus == 0
        } catch {
            return true          // cannot tell: do not restart
        }
    }

    private static func canBind(port: Int) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port)).bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bound = withUnsafePointer(to: &addr) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return bound == 0
    }

    /// A free port on 127.0.0.1: the preferred one if available, else one chosen by the kernel.
    static func freePort() throws -> Int {
        if canBind(port: preferredPort) { return preferredPort }
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw LaunchError(description: "Could not create a socket to find a free port.") }
        defer { close(fd) }

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")

        let bound = withUnsafePointer(to: &addr) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0 else { throw LaunchError(description: "Could not bind to 127.0.0.1 to find a free port.") }

        var out = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let named = withUnsafeMutablePointer(to: &out) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(fd, $0, &len)
            }
        }
        guard named == 0 else { throw LaunchError(description: "Could not read the free port number.") }
        let port = Int(UInt16(bigEndian: out.sin_port))
        guard port > 0 else { throw LaunchError(description: "The system returned an invalid port.") }
        return port
    }

    /// 32 random bytes, hex encoded (64 characters).
    static func randomToken() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else {
            throw LaunchError(description: "Could not generate a secure session token.")
        }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }

    // MARK: - Start

    func start() throws {
        let fm = FileManager.default
        let backendDir = (projectRoot as NSString).appendingPathComponent("backend")
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: backendDir, isDirectory: &isDir), isDir.boolValue else {
            throw LaunchError(description:
                "The Market Lens project folder was not found.\nExpected the backend at:\n\(backendDir)\n\n"
                + "If you moved the project, run scripts/build-macos.sh --install again from its new location.")
        }

        var argv: [String]
        if let uv = BackendProcess.findUV() {
            argv = [uv, "run", "--project", backendDir, "--frozen", "python", "-m", "marketlens.serve"]
        } else {
            let venvPython = (backendDir as NSString).appendingPathComponent(".venv/bin/python")
            guard fm.isExecutableFile(atPath: venvPython) else {
                throw LaunchError(description:
                    "The 'uv' tool was not found (looked in /opt/homebrew/bin, /usr/local/bin and ~/.local/bin).\n"
                    + "Run scripts/setup.sh in the project folder, then open Market Lens again.")
            }
            argv = [venvPython, "-m", "marketlens.serve"]
        }

        port = try BackendProcess.freePort()
        token = try BackendProcess.randomToken()

        Paths.ensureDirectories()
        Paths.rotateIfLarge(Paths.backendLog, limitBytes: 10 * 1024 * 1024)
        let logPath = Paths.backendLog.path
        if !fm.fileExists(atPath: logPath) {
            fm.createFile(atPath: logPath, contents: nil)
        }
        if let handle = FileHandle(forWritingAtPath: logPath) {
            handle.seekToEndOfFile()
            let stamp = Log.stamp()
            handle.write("\n=== \(stamp) shell starting backend on 127.0.0.1:\(port) ===\n".data(using: .utf8) ?? Data())
            try? handle.close()
        }

        // Environment: inherit, then make PATH usable (Finder gives apps a minimal one).
        var env = ProcessInfo.processInfo.environment
        let home = NSHomeDirectory()
        var pathParts = ["/opt/homebrew/bin", "/usr/local/bin", "\(home)/.local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        for part in (env["PATH"] ?? "").split(separator: ":").map(String.init) where !pathParts.contains(part) {
            pathParts.append(part)
        }
        env["PATH"] = pathParts.joined(separator: ":")
        env["ML_PORT"] = String(port)
        env["ML_TOKEN"] = token
        env["ML_PARENT_PID"] = String(getpid())
        env["ML_STATIC_DIR"] = staticDir
        env["ML_MODE"] = "app"
        env["PYTHONUNBUFFERED"] = "1"
        env.removeValue(forKey: "VIRTUAL_ENV")
        env.removeValue(forKey: "PYTHONHOME")
        env.removeValue(forKey: "PYTHONPATH")

        // File actions: stdin from /dev/null, stdout+stderr appended to backend.log, cwd = backend/.
        var fileActions: posix_spawn_file_actions_t?
        guard posix_spawn_file_actions_init(&fileActions) == 0 else {
            throw LaunchError(description: "Could not prepare to start the backend (file actions).")
        }
        defer { posix_spawn_file_actions_destroy(&fileActions) }
        posix_spawn_file_actions_addopen(&fileActions, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&fileActions, 1, logPath, O_WRONLY | O_CREAT | O_APPEND, 0o644)
        posix_spawn_file_actions_adddup2(&fileActions, 1, 2)
        posix_spawn_file_actions_addchdir_np(&fileActions, backendDir)

        // Attributes: own process group (pgid == child pid), default signal handling,
        // empty signal mask, and no inherited file descriptors.
        var attr: posix_spawnattr_t?
        guard posix_spawnattr_init(&attr) == 0 else {
            throw LaunchError(description: "Could not prepare to start the backend (spawn attributes).")
        }
        defer { posix_spawnattr_destroy(&attr) }
        posix_spawnattr_setpgroup(&attr, 0)
        var defaults = sigset_t()
        sigemptyset(&defaults)
        for sig in [SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGPIPE, SIGCHLD, SIGUSR1, SIGUSR2] {
            sigaddset(&defaults, sig)
        }
        posix_spawnattr_setsigdefault(&attr, &defaults)
        var mask = sigset_t()
        sigemptyset(&mask)
        posix_spawnattr_setsigmask(&attr, &mask)
        let flags = POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_CLOEXEC_DEFAULT
        posix_spawnattr_setflags(&attr, Int16(flags))

        var cArgs: [UnsafeMutablePointer<CChar>?] = argv.map { strdup($0) }
        cArgs.append(nil)
        var cEnv: [UnsafeMutablePointer<CChar>?] = env.map { strdup("\($0.key)=\($0.value)") }
        cEnv.append(nil)
        defer {
            for ptr in cArgs where ptr != nil { free(ptr) }
            for ptr in cEnv where ptr != nil { free(ptr) }
        }

        var child: pid_t = 0
        let rc = posix_spawn(&child, argv[0], &fileActions, &attr, cArgs, cEnv)
        guard rc == 0, child > 0 else {
            throw LaunchError(description: "Could not start the backend: \(String(cString: strerror(rc))).\nCommand: \(argv.joined(separator: " "))")
        }
        pid = child
        hasExited = false
        stopping = false
        Log.write("backend spawned pid=\(child) pgid=\(child) port=\(port) cmd=\(argv.joined(separator: " "))")

        let source = DispatchSource.makeProcessSource(identifier: child, eventMask: .exit, queue: .main)
        source.setEventHandler { [weak self] in
            guard let self = self else { return }
            var status: Int32 = 0
            let reaped = waitpid(child, &status, WNOHANG)
            if reaped == child {
                self.exitCode = BackendProcess.decodeExit(status)
            }
            self.hasExited = true
            self.exitSource?.cancel()
            self.exitSource = nil
            Log.write("backend leader pid=\(child) exited code=\(self.exitCode) stopping=\(self.stopping)")
            if !self.stopping {
                self.onExit?(self.exitCode)
            }
        }
        source.resume()
        exitSource = source
    }

    private static func decodeExit(_ status: Int32) -> Int32 {
        let low = status & 0x7f
        if low == 0 { return (status >> 8) & 0xff }  // normal exit
        return -low  // killed by signal `low`
    }

    // MARK: - Stop

    private func groupAlive(_ pgid: pid_t) -> Bool {
        if kill(-pgid, 0) == 0 { return true }
        return errno == EPERM
    }

    /// Synchronous: SIGTERM the process group, wait up to 3 s, then SIGKILL the group.
    func stop() {
        guard pid > 0 else { return }
        let leader = pid
        stopping = true
        exitSource?.cancel()
        exitSource = nil

        var status: Int32 = 0
        _ = waitpid(leader, &status, WNOHANG)
        if groupAlive(leader) {
            Log.write("stopping backend group \(leader): SIGTERM")
            kill(-leader, SIGTERM)
            let deadline = Date().addingTimeInterval(3.0)
            while Date() < deadline {
                _ = waitpid(leader, &status, WNOHANG)
                if !groupAlive(leader) { break }
                usleep(50_000)
            }
            if groupAlive(leader) {
                Log.write("backend group \(leader) still alive after 3 s: SIGKILL")
                kill(-leader, SIGKILL)
                let killDeadline = Date().addingTimeInterval(2.0)
                while Date() < killDeadline {
                    _ = waitpid(leader, &status, WNOHANG)
                    if !groupAlive(leader) { break }
                    usleep(50_000)
                }
            }
        }
        _ = waitpid(leader, &status, WNOHANG)
        Log.write("backend group \(leader) stopped (alive=\(groupAlive(leader)))")
        hasExited = true
        pid = 0
    }
}

/// Polls GET /health until the backend answers {"status":"ok"}.
final class HealthPoller {
    private let session: URLSession
    private var cancelled = false

    init() {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 2
        config.timeoutIntervalForResource = 3
        config.connectionProxyDictionary = [:]  // always talk to loopback directly
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: config)
    }

    func cancel() {
        cancelled = true
        session.invalidateAndCancel()
    }

    /// `completion` runs on the main queue with nil on success or a message on failure.
    func wait(port: Int, token: String, timeout: TimeInterval,
              stillRunning: @escaping () -> Bool,
              completion: @escaping (String?) -> Void) {
        let deadline = Date().addingTimeInterval(timeout)
        guard let url = URL(string: "http://127.0.0.1:\(port)/health") else {
            completion("Invalid health URL.")
            return
        }
        func attempt() {
            if cancelled { return }
            if !stillRunning() {
                completion("The backend stopped before it became ready.")
                return
            }
            if Date() > deadline {
                completion("The backend did not become ready within \(Int(timeout)) seconds.")
                return
            }
            var request = URLRequest(url: url)
            request.setValue(token, forHTTPHeaderField: "X-ML-Token")
            let task = session.dataTask(with: request) { [weak self] data, response, _ in
                var healthy = false
                var foreign = false
                if let http = response as? HTTPURLResponse, http.statusCode == 200, let data = data,
                   let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                   (obj["status"] as? String) == "ok" {
                    healthy = true
                    // Optional extra: if the backend reports token_ok=false, something else owns this port.
                    if let tokenOK = obj["token_ok"] as? Bool, tokenOK == false { foreign = true }
                }
                DispatchQueue.main.async {
                    guard let self = self, !self.cancelled else { return }
                    if foreign {
                        completion("Another program answered on the chosen port. Please try again.")
                    } else if healthy {
                        completion(nil)
                    } else {
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { attempt() }
                    }
                }
            }
            task.resume()
        }
        attempt()
    }
}
