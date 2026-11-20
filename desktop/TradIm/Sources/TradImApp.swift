import SwiftUI

@main
struct TradImApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel.shared

    var body: some Scene {
        Window("tradIm", id: "main") {
            MainView()
                .environmentObject(model)
        }
        .defaultSize(width: 1280, height: 820)
        .commands { TradImCommands(model: model) }

        Settings {
            SettingsView()
                .environmentObject(model)
        }

        MenuBarExtra {
            MenuBarView()
                .environmentObject(model)
        } label: {
            MenuBarLabel(model: model)
        }
        .menuBarExtraStyle(.window)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    /// Closing the window keeps the app (and menu bar status) running.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}

struct TradImCommands: Commands {
    @ObservedObject var model: AppModel

    var body: some Commands {
        CommandMenu("Environment") {
            ForEach(TradingEnv.allCases) { env in
                Button(env.title) { model.selected = env }
                    .keyboardShortcut(KeyEquivalent(env.shortcut))
                    .disabled(model.webURL(for: env) == nil)
            }
            Divider()
            Toggle("Keep Window on Top", isOn: $model.floatOnTop)
                .keyboardShortcut("t", modifiers: [.command, .option])
        }
        CommandGroup(after: .toolbar) {
            Button("Reload") { model.reload() }
                .keyboardShortcut("r")
            Button("Back") { model.goBack() }
                .keyboardShortcut("[")
            Button("Forward") { model.goForward() }
                .keyboardShortcut("]")
            Button("Dashboard Home") { model.goHome() }
                .keyboardShortcut("h", modifiers: [.command, .shift])
            Divider()
        }
    }
}

enum Fmt {
    static func money(_ value: Double) -> String {
        value.formatted(.currency(code: "USD"))
    }

    static func signedPercent(_ value: Double) -> String {
        value.formatted(.percent.precision(.fractionLength(2)).sign(strategy: .always()))
    }
}
