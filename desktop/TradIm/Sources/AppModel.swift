import AppKit
import WebKit
import ServiceManagement

/// Paper and live each run their own backend, database and web session, so
/// nothing from one can leak into the other.
enum Profile: String, CaseIterable, Identifiable {
    case paper, live

    var id: String { rawValue }
    var title: String { self == .paper ? "Paper" : "Live" }
    var shortcut: Character { self == .paper ? "1" : "2" }
    var port: Int { self == .paper ? 47311 : 47312 }

    var alpacaURL: String {
        self == .paper ? "https://paper-api.alpaca.markets" : "https://api.alpaca.markets"
    }

    fileprivate var storeID: UUID {
        self == .paper
            ? UUID(uuidString: "6B8A9C2E-1F3D-4E5A-9B7C-1A2B3C4D5E11")!
            : UUID(uuidString: "6B8A9C2E-1F3D-4E5A-9B7C-1A2B3C4D5E12")!
    }
}

/// Light/dark for the whole app. The dashboard follows too: the web view
/// reports the app's appearance as the page's `prefers-color-scheme`.
enum Appearance: String, CaseIterable, Identifiable {
    case system, light, dark

    var id: String { rawValue }
    var title: String { rawValue.capitalized }

    var nsAppearance: NSAppearance? {
        switch self {
        case .system: return nil
        case .light: return NSAppearance(named: .aqua)
        case .dark: return NSAppearance(named: .darkAqua)
        }
    }
}

/// What the backend says about itself (/health) plus the account snapshot.
/// Mode always comes from the backend, which is what places the orders.
struct EnvStatus {
    var isLive: Bool?
    var liveTradingEnabled = false
    var equity: Double?
    var lastEquity: Double?
    var error: String?
    var updated: Date?

    var dayChange: Double? {
        guard let equity, let lastEquity, lastEquity > 0 else { return nil }
        return equity - lastEquity
    }
    var dayChangePct: Double? {
        guard let change = dayChange, let lastEquity else { return nil }
        return change / lastEquity
    }
    var modeLabel: String {
        switch isLive {
        case .some(true): return "LIVE"
        case .some(false): return "PAPER"
        case .none: return "—"
        }
    }
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    @Published var selected: Profile {
        didSet { defaults.set(selected.rawValue, forKey: "selectedProfile") }
    }
    @Published var floatOnTop: Bool {
        didSet { defaults.set(floatOnTop, forKey: "floatOnTop") }
    }
    @Published var appearance: Appearance {
        didSet {
            defaults.set(appearance.rawValue, forKey: "appearance")
            applyAppearance()
        }
    }
    @Published private(set) var status: [Profile: EnvStatus] = [:]
    @Published private(set) var backendStates: [Profile: BackendState] = [:]
    @Published private(set) var loadErrors: [Profile: String] = [:]
    /// Which profiles have Alpaca keys. Cached so views don't hit the Keychain.
    @Published private(set) var configuredProfiles: [Profile] = []

    private let defaults = UserDefaults.standard
    private var backends: [Profile: Backend] = [:]
    private var webViews: [Profile: WKWebView] = [:]
    private var coordinators: [Profile: WebCoordinator] = [:]
    private var pollTask: Task<Void, Never>?
    private var activity: NSObjectProtocol?

    private init() {
        selected = Profile(rawValue: defaults.string(forKey: "selectedProfile") ?? "") ?? .paper
        floatOnTop = defaults.bool(forKey: "floatOnTop")
        appearance = Appearance(rawValue: defaults.string(forKey: "appearance") ?? "") ?? .system
        applyAppearance()
        // Keep the scheduler's timers on time while the app is in the
        // background; the Mac can still sleep.
        activity = ProcessInfo.processInfo.beginActivity(
            options: [.userInitiatedAllowingIdleSystemSleep],
            reason: "Runs scheduled trading jobs"
        )
        reloadConfiguration()
        startPolling()
    }

    func applyAppearance() {
        NSApplication.shared.appearance = appearance.nsAppearance
    }

    // MARK: Configuration

    func hasAlpacaKeys(_ profile: Profile) -> Bool {
        AlpacaSecret.allCases.allSatisfy { !(Keychain.get($0.account(profile)) ?? "").isEmpty }
    }

    /// Real-money orders also need this switch on (LIVE_TRADING_ENABLED).
    var liveOrdersAllowed: Bool {
        get { defaults.bool(forKey: "liveOrdersAllowed") }
        set {
            defaults.set(newValue, forKey: "liveOrdersAllowed")
            objectWillChange.send()
            restart(.live)
        }
    }

    /// Re-reads which profiles have keys and starts/stops backends to match.
    /// `restartRunning` restarts the ones already up, so changed keys apply.
    func reloadConfiguration(restartRunning: Bool = false) {
        configuredProfiles = Profile.allCases.filter(hasAlpacaKeys)
        for profile in Profile.allCases where !configuredProfiles.contains(profile) {
            backend(profile).stop()
            webViews[profile]?.removeFromSuperview()
            webViews[profile] = nil
            coordinators[profile] = nil
            status[profile] = nil
        }
        for profile in configuredProfiles {
            if backendStates[profile] == nil || backendStates[profile] == .stopped {
                backend(profile).start(environment: environment(for: profile))
            } else if restartRunning {
                restart(profile)
            }
        }
        if !configuredProfiles.contains(selected), let first = configuredProfiles.first {
            selected = first
        }
    }

    func restart(_ profile: Profile) {
        guard configuredProfiles.contains(profile) else { return }
        backend(profile).restart(environment: environment(for: profile))
    }

    private func environment(for profile: Profile) -> [String: String] {
        var env: [String: String] = [:]
        for secret in SharedSecret.allCases {
            if let value = Keychain.get(secret.rawValue), !value.isEmpty { env[secret.rawValue] = value }
        }
        for secret in AlpacaSecret.allCases {
            env[secret.rawValue] = Keychain.get(secret.account(profile)) ?? ""
        }
        if profile == .live && liveOrdersAllowed { env["LIVE_TRADING_ENABLED"] = "true" }
        return env
    }

    private func backend(_ profile: Profile) -> Backend {
        if let existing = backends[profile] { return existing }
        let backend = Backend(profile: profile) { [weak self] state in
            self?.backendStateChanged(profile, state)
        }
        backend.restartEnvironment = { [weak self] in self?.environment(for: profile) ?? [:] }
        backends[profile] = backend
        return backend
    }

    private func backendStateChanged(_ profile: Profile, _ state: BackendState) {
        backendStates[profile] = state
        if state == .running {
            loadDashboard(profile)
            refresh(profile)
        }
    }

    func stopAll() {
        backends.values.forEach { $0.stopAndWait() }
    }

    func showLogs() {
        let log = backend(selected).logFile
        NSWorkspace.shared.activateFileViewerSelecting([log])
    }

    func showData() {
        NSWorkspace.shared.activateFileViewerSelecting([Backend.dataDirectory])
    }

    var launchAtLogin: Bool {
        get { SMAppService.mainApp.status == .enabled }
        set {
            do {
                if newValue { try SMAppService.mainApp.register() }
                else { try SMAppService.mainApp.unregister() }
            } catch {
                NSLog("Launch at login change failed: \(error)")
            }
            objectWillChange.send()
        }
    }

    // MARK: Web views

    /// Web views live as long as the app, not the window, so closing the
    /// window keeps each dashboard's state.
    func webView(for profile: Profile) -> WKWebView? {
        if let existing = webViews[profile] { return existing }
        guard configuredProfiles.contains(profile) else { return nil }
        let backend = backend(profile)

        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore(forIdentifier: profile.storeID)
        // Hand the API token to the dashboard before any of its scripts run —
        // only when the page is actually this profile's backend.
        let origin = backend.baseURL.absoluteString
        let script = """
            if (location.origin === "\(origin)") { window.__TRADIM_TOKEN__ = "\(backend.token)"; }
            """
        config.userContentController.addUserScript(
            WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        )

        let webView = WKWebView(frame: .zero, configuration: config)
        webView.allowsBackForwardNavigationGestures = true
        webView.allowsMagnification = true
        webView.isInspectable = true
        let coordinator = WebCoordinator(profile: profile, origin: backend.baseURL, model: self)
        webView.navigationDelegate = coordinator
        webView.uiDelegate = coordinator

        webViews[profile] = webView
        coordinators[profile] = coordinator
        if backendStates[profile] == .running { loadDashboard(profile) }
        return webView
    }

    private func loadDashboard(_ profile: Profile) {
        guard let webView = webViews[profile] else { return }
        let home = backend(profile).baseURL.appending(path: "dashboard/")
        // After a backend restart, stay on the same page.
        if let current = webView.url, current.host == home.host, current.port == home.port {
            webView.reload()
        } else {
            webView.load(URLRequest(url: home))
        }
    }

    func reload() {
        loadErrors[selected] = nil
        if backendStates[selected] == .running {
            loadDashboard(selected)
        } else {
            restart(selected)
        }
        refresh(selected)
    }

    func goBack() { webViews[selected]?.goBack() }
    func goForward() { webViews[selected]?.goForward() }

    func goHome() {
        webViews[selected]?.load(URLRequest(url: backend(selected).baseURL.appending(path: "dashboard/")))
    }

    func setLoadError(_ message: String?, for profile: Profile) {
        loadErrors[profile] = message
    }

    // MARK: Status polling

    private func startPolling() {
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                self?.refreshAll()
                try? await Task.sleep(for: .seconds(60))
            }
        }
    }

    func refreshAll() {
        for profile in configuredProfiles { refresh(profile) }
    }

    func refresh(_ profile: Profile) {
        guard backendStates[profile] == .running else { return }
        Task { await poll(profile) }
    }

    private func poll(_ profile: Profile) async {
        let backend = backend(profile)
        var next = status[profile] ?? EnvStatus()
        do {
            let health: Health = try await fetch(backend, path: "health")
            next.isLive = health.alpaca_mode == "live"
            next.liveTradingEnabled = health.live_trading_enabled ?? false
            next.error = nil
            let account: Account = try await fetch(backend, path: "api/account")
            next.equity = account.equity
            next.lastEquity = account.last_equity
        } catch {
            next.error = next.isLive == nil ? "Backend unreachable" : "Couldn't load the Alpaca account"
        }
        next.updated = Date()
        status[profile] = next
    }

    /// Merges history from the old Railway Postgres into `profile`'s database.
    /// Returns rows added per table. The URL is only passed through, never stored.
    func importHistory(from sourceURL: String, into profile: Profile) async throws -> [String: Int] {
        guard backendStates[profile] == .running else {
            throw ImportError(message: "The \(profile.title.lowercased()) backend isn't running.")
        }
        let backend = backend(profile)
        var request = URLRequest(url: backend.baseURL.appending(path: "api/import/postgres"), timeoutInterval: 300)
        request.httpMethod = "POST"
        request.setValue("Bearer \(backend.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(["source_url": sourceURL])
        let (data, response) = try await URLSession.shared.data(for: request)
        if (response as? HTTPURLResponse)?.statusCode == 200 {
            refresh(profile)
            return try JSONDecoder().decode(ImportResult.self, from: data).added
        }
        throw ImportError(message: Self.errorDetail(data) ?? "Import failed.")
    }

    /// FastAPI errors: {"detail": "..."} or, for validation, {"detail": [{"msg": "..."}]}.
    private static func errorDetail(_ data: Data) -> String? {
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        if let detail = json["detail"] as? String { return detail }
        if let first = (json["detail"] as? [[String: Any]])?.first, let msg = first["msg"] as? String {
            return msg.replacingOccurrences(of: "Value error, ", with: "")
        }
        return nil
    }

    struct ImportError: LocalizedError {
        let message: String
        var errorDescription: String? { message }
    }

    private struct ImportResult: Decodable {
        let added: [String: Int]
    }

    private func fetch<T: Decodable>(_ backend: Backend, path: String) async throws -> T {
        var request = URLRequest(url: backend.baseURL.appending(path: path), timeoutInterval: 15)
        request.setValue("Bearer \(backend.token)", forHTTPHeaderField: "Authorization")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(T.self, from: data)
    }

    private struct Health: Decodable {
        let alpaca_mode: String
        let live_trading_enabled: Bool?
    }

    private struct Account: Decodable {
        let equity: Double
        let last_equity: Double?
    }
}
