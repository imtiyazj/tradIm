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
    /// Closing the window keeps the app, its backends and the menu bar running.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated { AppModel.shared.stopAll() }
    }
}

struct TradImCommands: Commands {
    @ObservedObject var model: AppModel

    var body: some Commands {
        CommandMenu("Profile") {
            ForEach(Profile.allCases) { profile in
                Button(profile.title) { model.selected = profile }
                    .keyboardShortcut(KeyEquivalent(profile.shortcut))
                    .disabled(!model.configuredProfiles.contains(profile))
            }
            Divider()
            Toggle("Keep Window on Top", isOn: $model.floatOnTop)
                .keyboardShortcut("t", modifiers: [.command, .option])
        }
        CommandGroup(after: .toolbar) {
            Picker("Appearance", selection: $model.appearance) {
                ForEach(Appearance.allCases) { Text($0.title).tag($0) }
            }
            Divider()
            Button("Reload") { model.reload() }
                .keyboardShortcut("r")
            Button("Back") { model.goBack() }
                .keyboardShortcut("[")
            Button("Forward") { model.goForward() }
                .keyboardShortcut("]")
            Button("Dashboard Home") { model.goHome() }
                .keyboardShortcut("h", modifiers: [.command, .shift])
            Button("Show Backend Log") { model.showLogs() }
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
