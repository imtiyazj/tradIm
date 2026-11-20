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
            if model.configuredEnvs.isEmpty {
                Text("No dashboards configured yet.").foregroundStyle(.secondary)
            }
            ForEach(model.configuredEnvs) { env in
                Button { open(env) } label: { EnvRow(env: env, status: model.status[env] ?? EnvStatus()) }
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

    private func open(_ env: TradingEnv) {
        model.selected = env
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
    }
}

private struct EnvRow: View {
    let env: TradingEnv
    let status: EnvStatus

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(env.title).font(.headline)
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
        if status.isLive != nil && status.equity == nil { return "Sign in to see the account" }
        guard let updated = status.updated else { return "Checking…" }
        return "Updated \(updated.formatted(date: .omitted, time: .shortened))"
    }
}
