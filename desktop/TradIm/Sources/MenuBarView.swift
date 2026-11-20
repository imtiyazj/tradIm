import SwiftUI

struct MenuBarLabel: View {
    @ObservedObject var model: AppModel

    var body: some View {
        let status = model.status[model.selected]
        HStack(spacing: 4) {
            Image(systemName: status?.isLive == true ? "chart.line.uptrend.xyaxis.circle.fill" : "chart.line.uptrend.xyaxis")
            if let pct = status?.dayChangePct {
                Text(Fmt.signedPercent(pct)).monospacedDigit()
            }
        }
    }
}

struct MenuBarView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if model.configuredProfiles.isEmpty {
                Text("Add your Alpaca keys in Settings to start.").foregroundStyle(.secondary)
            }
            ForEach(model.configuredProfiles) { profile in
                Button { open(profile) } label: { ProfileRow(profile: profile, status: model.status[profile] ?? EnvStatus()) }
                    .buttonStyle(.plain)
            }
            Divider()
            HStack {
                Button("Open tradIm") { open(model.selected) }
                Button("Refresh", action: model.refreshAll)
                Spacer()
                Button("Quit") { NSApp.terminate(nil) }
            }
        }
        .padding(14)
        .frame(width: 320)
        .onAppear(perform: model.refreshAll)
    }

    private func open(_ profile: Profile) {
        model.selected = profile
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
    }
}

private struct ProfileRow: View {
    let profile: Profile
    let status: EnvStatus

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(profile.title).font(.headline)
                    ModeBadge(status: status)
                }
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(status.equity.map(Fmt.money) ?? "—").monospacedDigit()
                if let change = status.dayChange, let pct = status.dayChangePct {
                    Text("\(change >= 0 ? "+" : "")\(Fmt.money(change)) (\(Fmt.signedPercent(pct)))")
                        .font(.caption)
                        .monospacedDigit()
                        .foregroundStyle(change >= 0 ? .green : .red)
                }
            }
        }
        .contentShape(Rectangle())
    }

    private var detail: String {
        if let error = status.error { return error }
        guard let updated = status.updated else { return "Checking…" }
        return "Updated \(updated.formatted(date: .omitted, time: .shortened))"
    }
}
