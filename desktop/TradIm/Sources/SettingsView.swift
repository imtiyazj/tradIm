import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Form {
            EnvURLFields()
            Section("Window") {
                Toggle("Keep window on top of other apps", isOn: $model.floatOnTop)
                Toggle("Open tradIm when I log in", isOn: $model.launchAtLogin)
                Text("Closing the window keeps tradIm running in the menu bar. Quit from the menu bar icon or with ⌘Q.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .frame(width: 520)
    }
}

/// First-run screen shown until at least one dashboard URL is set.
struct SetupView: View {
    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: "chart.line.uptrend.xyaxis")
                .font(.system(size: 44))
                .foregroundStyle(.green)
            Text("Connect tradIm to your dashboards").font(.title2.weight(.semibold))
            Text("Paste the Railway URL of the frontend service for each environment. You can add the other one later in Settings.")
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)
            Form { EnvURLFields() }
                .formStyle(.grouped)
                .frame(width: 520)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct EnvURLFields: View {
    @EnvironmentObject private var model: AppModel
    @State private var web: [TradingEnv: String] = [:]
    @State private var api: [TradingEnv: String] = [:]
    @State private var saved = false

    var body: some View {
        ForEach(TradingEnv.allCases) { env in
            Section {
                TextField("Dashboard URL", text: binding($web, env),
                          prompt: Text("https://your-frontend.up.railway.app"))
                TextField("Backend URL (optional)", text: binding($api, env),
                          prompt: Text("Found automatically from the dashboard"))
            } header: {
                Text(env == .staging ? "Staging · paper money" : "Production · real money")
            }
        }
        Section {
            HStack {
                if saved { Text("Saved").foregroundStyle(.secondary) }
                Spacer()
                Button("Save", action: save)
                    .keyboardShortcut(.defaultAction)
                    .disabled(!isValid)
            }
        } footer: {
            if !isValid {
                Text("Enter a full URL, e.g. https://halal-trader.up.railway.app").foregroundStyle(.red)
            }
        }
        .onAppear(perform: load)
    }

    private var isValid: Bool {
        TradingEnv.allCases.allSatisfy { env in
            let w = web[env, default: ""], a = api[env, default: ""]
            return (w.isEmpty || AppModel.normalizedURL(w) != nil)
                && (a.isEmpty || AppModel.normalizedURL(a) != nil)
        }
    }

    private func load() {
        for env in TradingEnv.allCases {
            web[env] = model.webURLString(for: env)
            api[env] = model.apiURLOverride(for: env)
        }
    }

    private func save() {
        for env in TradingEnv.allCases {
            model.setURLs(for: env, web: web[env, default: ""], api: api[env, default: ""])
        }
        if model.webURL(for: model.selected) == nil, let first = model.configuredEnvs.first {
            model.selected = first
        }
        saved = true
    }

    private func binding(_ dict: Binding<[TradingEnv: String]>, _ env: TradingEnv) -> Binding<String> {
        Binding(
            get: { dict.wrappedValue[env, default: ""] },
            set: { dict.wrappedValue[env] = $0; saved = false }
        )
    }
}
