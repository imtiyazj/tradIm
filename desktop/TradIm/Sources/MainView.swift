import SwiftUI
import WebKit

struct MainView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openSettings) private var openSettings

    private var status: EnvStatus { model.status[model.selected] ?? EnvStatus() }

    var body: some View {
        Group {
            if model.configuredProfiles.isEmpty {
                SetupView()
            } else {
                VStack(spacing: 0) {
                    if status.isLive == true { LiveBanner(tradingEnabled: status.liveTradingEnabled) }
                    ZStack {
                        WebContainer(model: model)
                        switch model.backendStates[model.selected] {
                        case .failed(let message):
                            LoadErrorView(title: "The \(model.selected.title.lowercased()) backend isn't running",
                                          message: message, retry: model.reload, showLog: model.showLogs)
                        case .starting, .stopped, .none:
                            ProgressView("Starting \(model.selected.title.lowercased()) backend…")
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .background(.background)
                        case .running:
                            if let error = model.loadErrors[model.selected] {
                                LoadErrorView(title: "Couldn't load the dashboard",
                                              message: error, retry: model.reload, showLog: model.showLogs)
                            }
                        }
                    }
                }
            }
        }
        .frame(minWidth: 900, minHeight: 600)
        .navigationTitle("tradIm")
        .navigationSubtitle(model.configuredProfiles.isEmpty ? "" : "\(model.selected.title) · \(status.modeLabel)")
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
            if model.configuredProfiles.count > 1 {
                Picker("Profile", selection: $model.selected) {
                    ForEach(model.configuredProfiles) { profile in
                        Text(profile.title).tag(profile)
                    }
                }
                .pickerStyle(.segmented)
                .help("⌘1 Paper · ⌘2 Live")
            }
        }
        ToolbarItemGroup(placement: .primaryAction) {
            if !model.configuredProfiles.isEmpty {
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
                 : "LIVE ACCOUNT: real-money orders are off (Settings)")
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
    let title: String
    let message: String
    let retry: () -> Void
    let showLog: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: "exclamationmark.triangle").font(.largeTitle).foregroundStyle(.secondary)
            Text(title).font(.headline)
            Text(message).foregroundStyle(.secondary).multilineTextAlignment(.center)
            HStack {
                Button("Show Log", action: showLog)
                Button("Try Again", action: retry).keyboardShortcut(.defaultAction)
            }
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.background)
    }
}

/// Hosts every profile's web view at once and shows only the selected one,
/// so switching is instant and neither page reloads.
private struct WebContainer: NSViewRepresentable {
    @ObservedObject var model: AppModel

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ container: NSView, context: Context) {
        for profile in Profile.allCases {
            guard let webView = model.webView(for: profile) else { continue }
            if webView.superview !== container {
                webView.removeFromSuperview()
                webView.frame = container.bounds
                webView.autoresizingMask = [.width, .height]
                container.addSubview(webView)
            }
            let hidden = profile != model.selected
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
