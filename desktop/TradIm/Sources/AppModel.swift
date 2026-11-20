import AppKit
import WebKit
import ServiceManagement

/// The two Railway deployments. Each gets its own website data store, so the
/// Clerk sign-ins (and everything else in the browser session) never mix.
enum TradingEnv: String, CaseIterable, Identifiable {
    case staging, production

    var id: String { rawValue }
    var title: String { self == .staging ? "Staging" : "Production" }
    var shortcut: Character { self == .staging ? "1" : "2" }

    fileprivate var storeID: UUID {
        self == .staging
            ? UUID(uuidString: "6B8A9C2E-1F3D-4E5A-9B7C-1A2B3C4D5E01")!
            : UUID(uuidString: "6B8A9C2E-1F3D-4E5A-9B7C-1A2B3C4D5E02")!
    }
}

/// What the backend says about itself (/health) plus the account snapshot.
/// Mode always comes from the backend — it's the backend's ALPACA_BASE_URL
/// that decides whether orders use real money.
struct EnvStatus {
    var isLive: Bool?
    var liveTradingEnabled = false
    var backendEnv: String?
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

    @Published var selected: TradingEnv {
        didSet { defaults.set(selected.rawValue, forKey: "selectedEnv") }
    }
    @Published var floatOnTop: Bool {
        didSet { defaults.set(floatOnTop, forKey: "floatOnTop") }
    }
    @Published private(set) var status: [TradingEnv: EnvStatus] = [:]
    @Published private(set) var loadErrors: [TradingEnv: String] = [:]

    private let defaults = UserDefaults.standard
    private var webViews: [TradingEnv: WKWebView] = [:]
    private var coordinators: [TradingEnv: WebCoordinator] = [:]
    private var pollTask: Task<Void, Never>?

    private init() {
        selected = TradingEnv(rawValue: defaults.string(forKey: "selectedEnv") ?? "") ?? .staging
        floatOnTop = defaults.bool(forKey: "floatOnTop")
        if webURL(for: selected) == nil,
           let other = TradingEnv.allCases.first(where: { webURL(for: $0) != nil }) {
            selected = other
        }
        startPolling()
    }

    // MARK: Settings

    func webURLString(for env: TradingEnv) -> String {
        defaults.string(forKey: "webURL.\(env.rawValue)") ?? ""
    }

    func webURL(for env: TradingEnv) -> URL? {
        Self.normalizedURL(webURLString(for: env))
    }

    /// Optional; normally discovered from the dashboard's `tradim-api-url` meta tag.
    func apiURLOverride(for env: TradingEnv) -> String {
        defaults.string(forKey: "apiURL.\(env.rawValue)") ?? ""
    }

    func setURLs(for env: TradingEnv, web: String, api: String) {
        let web = web.trimmingCharacters(in: .whitespaces)
        let api = api.trimmingCharacters(in: .whitespaces)
        let changed = web != webURLString(for: env)
        defaults.set(web, forKey: "webURL.\(env.rawValue)")
        defaults.set(api, forKey: "apiURL.\(env.rawValue)")
        if changed {
            webViews[env]?.removeFromSuperview()
            webViews[env] = nil
            coordinators[env] = nil
            loadErrors[env] = nil
            status[env] = nil
        }
        objectWillChange.send()
        refreshAll()
    }

    var configuredEnvs: [TradingEnv] { TradingEnv.allCases.filter { webURL(for: $0) != nil } }

    static func normalizedURL(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespaces)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = "https://" + s }
        guard let url = URL(string: s), url.host != nil else { return nil }
        return url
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

    /// Web views live as long as the app, not the window — closing the window
    /// keeps both sessions signed in and the menu bar status updating.
    func webView(for env: TradingEnv) -> WKWebView? {
        if let existing = webViews[env] { return existing }
        guard let url = webURL(for: env) else { return nil }

        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore(forIdentifier: env.storeID)
        // A Safari user agent keeps Google sign-in (via Clerk) from refusing
        // an embedded browser.
        config.applicationNameForUserAgent = "Version/18.0 Safari/605.1.15"

        let webView = WKWebView(frame: .zero, configuration: config)
        webView.allowsBackForwardNavigationGestures = true
        webView.allowsMagnification = true
        webView.isInspectable = true
        let coordinator = WebCoordinator(env: env, model: self)
        webView.navigationDelegate = coordinator
        webView.uiDelegate = coordinator
        webView.load(URLRequest(url: url))

        webViews[env] = webView
        coordinators[env] = coordinator
        return webView
    }

    func reload() {
        loadErrors[selected] = nil
        guard let webView = webViews[selected] else { return }
        if webView.url == nil, let url = webURL(for: selected) {
            webView.load(URLRequest(url: url))
        } else {
            webView.reload()
        }
        refresh(selected)
    }

    func goBack() { webViews[selected]?.goBack() }
    func goForward() { webViews[selected]?.goForward() }

    func goHome() {
        guard let url = webURL(for: selected) else { return }
        webViews[selected]?.load(URLRequest(url: url))
    }

    func setLoadError(_ message: String?, for env: TradingEnv) {
        loadErrors[env] = message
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
        for env in configuredEnvs { refresh(env) }
    }

    func refresh(_ env: TradingEnv) {
        Task { await poll(env) }
    }

    private func poll(_ env: TradingEnv) async {
        // Creating the web view here means the menu bar works even before the
        // window has shown that environment.
        guard let webView = webView(for: env) else { return }
        guard let api = await apiURL(for: env, webView: webView) else { return }

        var next = status[env] ?? EnvStatus()
        do {
            let (data, _) = try await fetch(api.appending(path: "health"), token: nil)
            let health = try JSONDecoder().decode(Health.self, from: data)
            next.isLive = health.alpaca_mode == "live"
            next.liveTradingEnabled = health.live_trading_enabled ?? false
            next.backendEnv = health.environment
            next.error = nil
        } catch {
            next.error = "Backend unreachable"
            status[env] = next
            return
        }

        // The account needs the signed-in user's Clerk token, borrowed from the page.
        if let token = await clerkToken(webView) {
            do {
                let (data, response) = try await fetch(api.appending(path: "api/account"), token: token)
                if (response as? HTTPURLResponse)?.statusCode == 200 {
                    let account = try JSONDecoder().decode(Account.self, from: data)
                    next.equity = account.equity
                    next.lastEquity = account.last_equity
                }
            } catch {
                NSLog("Account fetch failed for \(env.rawValue): \(error)")
            }
        }
        next.updated = Date()
        status[env] = next
    }

    private func apiURL(for env: TradingEnv, webView: WKWebView) async -> URL? {
        if let override = Self.normalizedURL(apiURLOverride(for: env)) { return override }
        let js = "document.querySelector('meta[name=\"tradim-api-url\"]')?.content ?? null"
        guard let value = try? await webView.evaluateJavaScript(js) as? String else { return nil }
        return Self.normalizedURL(value)
    }

    private func clerkToken(_ webView: WKWebView) async -> String? {
        let js = "if (!window.Clerk || !window.Clerk.session) return null; return await window.Clerk.session.getToken();"
        let value = try? await webView.callAsyncJavaScript(js, contentWorld: .page)
        return value as? String
    }

    private func fetch(_ url: URL, token: String?) async throws -> (Data, URLResponse) {
        var request = URLRequest(url: url, timeoutInterval: 15)
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        return try await URLSession.shared.data(for: request)
    }

    private struct Health: Decodable {
        let alpaca_mode: String
        let environment: String?
        let live_trading_enabled: Bool?
    }

    private struct Account: Decodable {
        let equity: Double
        let last_equity: Double?
    }
}
