import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Form {
            Section("Appearance") {
                Picker("Theme", selection: $model.appearance) {
                    ForEach(Appearance.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                Text("System follows your Mac's light or dark mode. The dashboard switches with it.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            KeysForm()
            Section("Window") {
                Toggle("Keep window on top of other apps", isOn: $model.floatOnTop)
                Toggle("Open tradIm when I log in", isOn: $model.launchAtLogin)
                Text("Closing the window keeps tradIm and its scheduled jobs running in the menu bar. Jobs only run while the Mac is awake; missed ones run when it wakes.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Section("Data") {
                HStack {
                    Button("Show Data Folder", action: model.showData)
                    Button("Show Backend Log", action: model.showLogs)
                }
                Text("Each profile keeps its own database on this Mac. Back it up with Time Machine.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            ImportSection()
        }
        .formStyle(.grouped)
        .frame(width: 540)
        .frame(minHeight: 600)
    }
}

/// First-run screen shown until a profile has Alpaca keys.
struct SetupView: View {
    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                Image(systemName: "chart.line.uptrend.xyaxis")
                    .font(.system(size: 44))
                    .foregroundStyle(.green)
                Text("Set up tradIm").font(.title2.weight(.semibold))
                Text("Everything runs on this Mac. Keys are stored in your Keychain and only sent to the services they belong to. Start with paper keys; you can add live keys later in Settings.")
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 460)
                Form { KeysForm() }
                    .formStyle(.grouped)
                    .frame(width: 540)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(40)
            .frame(maxWidth: .infinity)
        }
    }
}

private struct KeysForm: View {
    @EnvironmentObject private var model: AppModel
    @State private var values: [String: String] = [:]
    @State private var saved = false
    @State private var failed = false

    var body: some View {
        Section {
            TextField("API key ID", text: binding(AlpacaSecret.key.account(.paper)))
            SecureField("Secret key", text: binding(AlpacaSecret.secret.account(.paper)))
        } header: {
            Text("Paper trading")
        } footer: {
            Text("From the Paper account at app.alpaca.markets → API Keys.")
        }

        Section {
            TextField("API key ID", text: binding(AlpacaSecret.key.account(.live)))
            SecureField("Secret key", text: binding(AlpacaSecret.secret.account(.live)))
            Toggle("Allow real-money orders", isOn: $model.liveOrdersAllowed)
                .disabled(!model.configuredProfiles.contains(.live))
        } header: {
            Text("Live trading · real money")
        } footer: {
            Text("Live keys come from your Live account and differ from paper keys. With live keys saved you can see the account; orders stay blocked until real-money orders are allowed.")
        }

        Section("Research and alerts") {
            ForEach(SharedSecret.allCases) { secret in
                if secret.isSecret {
                    SecureField(secret.label, text: binding(secret.rawValue))
                } else {
                    TextField(secret.label, text: binding(secret.rawValue))
                }
            }
        }

        Section {
            HStack {
                if saved { Text("Saved to Keychain").foregroundStyle(.secondary) }
                if failed { Text("Couldn't save to Keychain").foregroundStyle(.red) }
                Spacer()
                Button("Save", action: save)
                    .keyboardShortcut(.defaultAction)
            }
        }
        .onAppear(perform: load)
    }

    private var accounts: [String] {
        Profile.allCases.flatMap { profile in AlpacaSecret.allCases.map { $0.account(profile) } }
            + SharedSecret.allCases.map(\.rawValue)
    }

    private func load() {
        for account in accounts { values[account] = Keychain.get(account) ?? "" }
    }

    private func save() {
        failed = !accounts.allSatisfy { Keychain.set(values[$0, default: ""], for: $0) }
        saved = !failed
        model.reloadConfiguration(restartRunning: true)
    }

    private func binding(_ account: String) -> Binding<String> {
        Binding(
            get: { values[account, default: ""] },
            set: { values[account] = $0; saved = false }
        )
    }
}


/// Merges signals, performance tracking, reports, trades and watchlist from
/// the old Railway Postgres into a profile. Runs inside that profile's
/// backend, so it can write to the app's sandboxed data.
private struct ImportSection: View {
    @EnvironmentObject private var model: AppModel
    @State private var profile: Profile = .paper
    @State private var sourceURL = ""
    @State private var importing = false
    @State private var result: String?
    @State private var failed = false

    var body: some View {
        Section {
            Picker("Into profile", selection: $profile) {
                ForEach(model.configuredProfiles) { Text($0.title).tag($0) }
            }
            SecureField("Postgres URL", text: $sourceURL, prompt: Text("postgresql://postgres:…@….proxy.rlwy.net:…/railway"))
            HStack {
                if importing { ProgressView().controlSize(.small) }
                if let result {
                    Text(result)
                        .font(.caption)
                        .foregroundStyle(failed ? .red : .secondary)
                        .textSelection(.enabled)
                }
                Spacer()
                Button("Import", action: runImport)
                    .disabled(importing || sourceURL.isEmpty || !model.configuredProfiles.contains(profile))
            }
        } header: {
            Text("Import history from Railway")
        } footer: {
            Text("In Railway, open the Postgres service of the environment to copy (your history is in staging) → Connect → Public Network, and copy the connection URL. Existing data is kept; running it again adds nothing. The URL isn't saved.")
        }
    }

    private func runImport() {
        importing = true
        result = nil
        let url = sourceURL
        Task {
            do {
                let added = try await model.importHistory(from: url, into: profile)
                let total = added.values.reduce(0, +)
                let parts = added.filter { $0.value > 0 }.sorted { $0.key < $1.key }
                    .map { "\($0.value) \($0.key.replacingOccurrences(of: "_", with: " "))" }
                result = total == 0 ? "Nothing new to import." : "Imported " + parts.joined(separator: ", ") + "."
                failed = false
                sourceURL = ""
            } catch {
                result = error.localizedDescription
                failed = true
            }
            importing = false
        }
    }
}
