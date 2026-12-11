import MaxKit
import SwiftUI

/// The Mac Settings scene: the shared Appearance screen on its own tab,
/// and devices, permissions, onboarding and dictation under General.
struct MacPermissionsView: View {
    @Environment(\.openURL) private var openURL
    @Environment(\.openWindow) private var openWindow
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale = "tr-TR"
    @State private var rows: [PermissionRow] = []
    @State private var loading = false
    @State private var issue: String?
    @State private var client: MaxClient?

    var body: some View {
        TabView {
            AppearanceSettingsScreen()
                .tabItem {
                    Label {
                        Text("Appearance")
                    } icon: {
                        MaxIcon.brush.image
                    }
                }
            generalTab
                .tabItem {
                    Label {
                        Text("General")
                    } icon: {
                        MaxIcon.settings.image
                    }
                }
        }
        .frame(minWidth: 540, minHeight: 600)
    }

    private var generalTab: some View {
        Form {
            Section("Devices") {
                MacDevicesSection()
            }
            Section("Permissions") {
                Text("Max reads these settings without changing them.")
                    .foregroundStyle(.secondary)
                if let issue {
                    Text(issue).foregroundStyle(.secondary)
                }
                ForEach(rows) { row in
                    permissionRow(row)
                }
                Button("Refresh", systemImage: "arrow.clockwise") {
                    Task { await refresh() }
                }
                .disabled(loading)
                if loading {
                    ProgressView().accessibilityLabel("Checking permissions")
                }
            }
            Section("Onboarding") {
                Text("The welcome window lists the grants Max needs and the dictation model.")
                    .foregroundStyle(.secondary)
                Button("Open onboarding") {
                    openWindow(id: "onboarding")
                }
                .accessibilityHint("Opens the welcome window")
            }
            Section("Dictation") {
                Picker("Language", selection: $dictationLocale) {
                    Text("Turkish").tag("tr-TR")
                    Text("English").tag("en-US")
                }
                .pickerStyle(.segmented)
                Text("Max turns your speech into text on this device.")
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .padding()
        .task { await refresh() }
    }

    private func permissionRow(_ row: PermissionRow) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(row.title)
                Text(row.status.label).foregroundStyle(.secondary)
                if row.pane.label != row.title {
                    Text(row.pane.label).font(.caption).foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
            Spacer()
            if let url = row.pane.settingsURL {
                Button("Open System Settings") {
                    openURL(url)
                }
                .accessibilityLabel("Open System Settings for \(row.pane.label)")
            }
        }
    }

    private func refresh() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            if client == nil {
                if case .ready(_, _, _, _, let connected) = await MacConnection.connect() {
                    client = connected
                }
            }
            guard let client else {
                rows = []
                issue = String(localized: "Couldn’t connect to Max. Open Max and try again.")
                return
            }
            let permissions = try await client.permissions()
            guard !Task.isCancelled else { return }
            rows = permissionRows(permissions)
            issue = nil
        } catch {
            guard !Task.isCancelled else { return }
            client = nil
            rows = []
            issue = String(
                localized: "Couldn’t read these permissions. You can check them in System Settings → Privacy & Security."
            )
        }
    }
}
