import Foundation

enum BackendState: Equatable {
    case stopped
    case starting
    case running
    case failed(String)
}

/// Runs one profile's bundled backend (Contents/Resources/backend) on
/// 127.0.0.1 and restarts it if it dies. The API token is generated once per
/// app launch and handed to both the process and the web view.
@MainActor
final class Backend {
    let profile: Profile
    let token: String
    private(set) var state: BackendState = .stopped { didSet { onChange(state) } }

    private let onChange: (BackendState) -> Void
    private var process: Process?
    private var stopping = false
    private var restartAttempts = 0

    init(profile: Profile, onChange: @escaping (BackendState) -> Void) {
        self.profile = profile
        self.onChange = onChange
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        token = bytes.map { String(format: "%02x", $0) }.joined()
    }

    var baseURL: URL { URL(string: "http://127.0.0.1:\(profile.port)")! }

    static var dataDirectory: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appending(path: "tradIm", directoryHint: .isDirectory)
    }

    static var logDirectory: URL {
        FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
            .appending(path: "Logs/tradIm", directoryHint: .isDirectory)
    }

    var logFile: URL { Self.logDirectory.appending(path: "\(profile.rawValue).log") }

    func start(environment secrets: [String: String]) {
        guard process == nil else { return }
        stopping = false
        state = .starting

        guard let resources = Bundle.main.resourceURL else { return }
        let executable = resources.appending(path: "backend/tradim-backend")
        guard FileManager.default.isExecutableFile(atPath: executable.path) else {
            state = .failed("Backend missing from the app bundle. Build with desktop/build.sh.")
            return
        }

        let dataDir = Self.dataDirectory.appending(path: profile.rawValue, directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(at: Self.logDirectory, withIntermediateDirectories: true)

        // Keep the previous run's log next to the new one.
        let previous = logFile.deletingPathExtension().appendingPathExtension("previous.log")
        try? FileManager.default.removeItem(at: previous)
        try? FileManager.default.moveItem(at: logFile, to: previous)
        FileManager.default.createFile(atPath: logFile.path, contents: nil)
        let log = try? FileHandle(forWritingTo: logFile)

        // A minimal environment: nothing inherited from the app but HOME/TMPDIR.
        var env = secrets
        env["HOME"] = NSHomeDirectory()
        env["TMPDIR"] = NSTemporaryDirectory()
        env["LANG"] = "en_US.UTF-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["DATABASE_URL"] = "sqlite:///" + dataDir.appending(path: "tradim.db").path
        env["TRADIM_WEB_DIR"] = resources.appending(path: "web").path
        env["TRADIM_PORT"] = String(profile.port)
        env["TRADIM_LOCAL_TOKEN"] = token
        env["TRADIM_PROFILE"] = profile.rawValue
        env["ALPACA_BASE_URL"] = profile.alpacaURL

        let process = Process()
        process.executableURL = executable
        process.currentDirectoryURL = dataDir
        process.environment = env
        process.standardOutput = log
        process.standardError = log
        process.terminationHandler = { [weak self] proc in
            let code = proc.terminationStatus
            Task { @MainActor in self?.processExited(proc, code: code) }
        }

        do {
            try process.run()
            self.process = process
            Task { await waitUntilHealthy() }
        } catch {
            state = .failed("Couldn't start the backend: \(error.localizedDescription)")
        }
    }

    func stop() {
        stopping = true
        process?.terminate()  // SIGTERM: uvicorn shuts down cleanly
        process = nil
        state = .stopped
    }

    /// Blocks briefly so the app can quit without orphaning the process.
    func stopAndWait() {
        guard let process else { return }
        stop()
        let deadline = Date().addingTimeInterval(3)
        while process.isRunning && Date() < deadline { usleep(50_000) }
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }

    func restart(environment: [String: String]) {
        stop()
        restartAttempts = 0
        // The old process needs a moment to release the port.
        Task {
            try? await Task.sleep(for: .seconds(1))
            start(environment: environment)
        }
    }

    private func waitUntilHealthy() async {
        let url = baseURL.appending(path: "health")
        for _ in 0..<60 {
            guard process != nil, state == .starting else { return }
            if let (_, response) = try? await URLSession.shared.data(from: url),
               (response as? HTTPURLResponse)?.statusCode == 200 {
                restartAttempts = 0
                state = .running
                return
            }
            try? await Task.sleep(for: .milliseconds(500))
        }
        if state == .starting { state = .failed("The backend didn't start within 30 seconds. See the log.") }
    }

    var restartEnvironment: (() -> [String: String])?

    private func processExited(_ exited: Process, code: Int32) {
        // Ignore a process we already replaced or stopped on purpose.
        guard exited === process, !stopping else { return }
        process = nil
        restartAttempts += 1
        guard restartAttempts <= 5, let environment = restartEnvironment?() else {
            state = .failed("The backend keeps stopping (exit code \(code)). See the log.")
            return
        }
        state = .failed("The backend stopped (exit code \(code)). Restarting…")
        Task {
            try? await Task.sleep(for: .seconds(Double(restartAttempts * 3)))
            if !stopping, process == nil { start(environment: environment) }
        }
    }
}
