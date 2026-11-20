import SwiftUI
import WebKit

struct MainView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openSettings) private var openSettings

    private var status: EnvStatus { model.status[model.selected] ?? EnvStatus() }

    var body: some View {
        Group {
            if model.configuredEnvs.isEmpty {
                SetupView()
            } else {
                VStack(spacing: 0) {
                    if status.isLive == true { LiveBanner(tradingEnabled: status.liveTradingEnabled) }
                    ZStack {
                        WebContainer(model: model)
                        if let error = model.loadErrors[model.selected] {
                            LoadErrorView(message: error, retry: model.reload)
                        }
                    }
                }
            }
        }
        .frame(minWidth: 900, minHeight: 600)
        .navigationTitle("tradIm")
        .navigationSubtitle(model.configuredEnvs.isEmpty ? "" : "\(model.selected.title) · \(status.modeLabel)")
        .background(WindowLevel(floating: model.floatOnTop))
        .toolbar { toolbar }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItemGroup(placement: .navigation) {
            Button(action: model.goBack) { Label("Back", systemImage: "chevron.left") }
            Button(action: model.goForward) { Label("Forward", systemImage: "chevron.right") }
        }
        ToolbarItem(placement: .principal) {
            if model.configuredEnvs.count > 1 {
                Picker("Environment", selection: $model.selected) {
                    ForEach(model.configuredEnvs) { env in
                        Text(env.title).tag(env)
                    }
                }
                .pickerStyle(.segmented)
                .help("⌘1 Staging · ⌘2 Production")
            }
        }
        ToolbarItemGroup(placement: .primaryAction) {
            if !model.configuredEnvs.isEmpty {
                HStack(spacing: 8) {
                    if let equity = status.equity {
                        Text(Fmt.money(equity)).monospacedDigit()
                    }
                    if let pct = status.dayChangePct {
                        Text(Fmt.signedPercent(pct))
                            .monospacedDigit()
                            .foregroundStyle(pct >= 0 ? .green : .red)
                    }
                    ModeBadge(status: status)
                }
                .padding(.horizontal, 4)
            }
            Button(action: model.reload) { Label("Reload", systemImage: "arrow.clockwise") }
            Toggle(isOn: $model.floatOnTop) { Label("Keep on Top", systemImage: "pin") }
                .help("Keep the window above other apps")
            Button { openSettings() } label: { Label("Settings", systemImage: "gearshape") }
        }
    }
}

struct ModeBadge: View {
    let status: EnvStatus

    var body: some View {
        Text(status.modeLabel)
            .font(.caption.weight(.bold))
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(color.opacity(0.18), in: Capsule())
            .foregroundStyle(color)
            .help(help)
    }

    private var color: Color {
        switch status.isLive {
        case .some(true): return .red
        case .some(false): return .orange
        case .none: return .secondary
        }
    }

    private var help: String {
        switch status.isLive {
        case .some(true): return "Live trading: orders use real money"
        case .some(false): return "Paper trading: orders are simulated"
        case .none: return status.error ?? "Checking backend…"
        }
    }
}

private struct LiveBanner: View {
    let tradingEnabled: Bool

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "exclamationmark.triangle.fill")
            Text(tradingEnabled
                 ? "LIVE TRADING: orders use real money"
                 : "LIVE ACCOUNT: order placement is disabled on the server")
                .fontWeight(.semibold)
        }
        .font(.callout)
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 5)
        .background(Color.red)
    }
}

private struct LoadErrorView: View {
    let message: String
    let retry: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: "wifi.exclamationmark").font(.largeTitle).foregroundStyle(.secondary)
            Text("Couldn't load the dashboard").font(.headline)
            Text(message).foregroundStyle(.secondary).multilineTextAlignment(.center)
            Button("Try Again", action: retry).keyboardShortcut(.defaultAction)
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.background)
    }
}

/// Hosts every environment's web view at once and shows only the selected
/// one, so switching is instant and neither page reloads.
private struct WebContainer: NSViewRepresentable {
    @ObservedObject var model: AppModel

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ container: NSView, context: Context) {
        for env in TradingEnv.allCases {
            guard let webView = model.webView(for: env) else { continue }
            if webView.superview !== container {
                webView.removeFromSuperview()
                webView.frame = container.bounds
                webView.autoresizingMask = [.width, .height]
                container.addSubview(webView)
            }
            let hidden = env != model.selected
            if webView.isHidden != hidden {
                webView.isHidden = hidden
                if !hidden { container.window?.makeFirstResponder(webView) }
            }
        }
    }
}

private struct WindowLevel: NSViewRepresentable {
    let floating: Bool

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ view: NSView, context: Context) {
        DispatchQueue.main.async {
            view.window?.level = floating ? .floating : .normal
        }
    }
}
