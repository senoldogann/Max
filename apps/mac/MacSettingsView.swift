import MaxKit
import SwiftUI

/// The Mac Settings window: a sidebar of sections, opening on the first
/// one. The first sections are the iOS Settings list exactly — same
/// items, same order, same names, from `SettingsCatalog` — and the
/// Mac-only built sections, Dictation and Setup, follow after a
/// separator. Nothing unbuilt is listed.
struct MacSettingsView: View {
    @Environment(\.openURL) private var openURL
    @Environment(\.openWindow) private var openWindow
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale = "tr-TR"
    @State private var selection: Section = .devices
    @State private var rows: [PermissionRow] = []
    @State private var loading = false
    @State private var issue: String?
    @State private var client: MaxClient?

    /// One sidebar section. The first three mirror the iOS Settings rows;
    /// Dictation and Setup exist only on the Mac.
    enum Section: String, CaseIterable, Identifiable {
        case devices
        case permissions
        case appearance
        case dictation
        case setup

        var id: String { rawValue }

        /// The iOS Settings row this section mirrors, when it has one.
        var catalogItem: SettingsItem? {
            switch self {
            case .devices, .permissions, .appearance:
                SettingsCatalog.rows.first { $0.id == rawValue.capitalized }
            case .dictation, .setup:
                nil
            }
        }

        var title: String {
            if let catalogItem {
                return catalogItem.title
            }
            switch self {
            case .dictation:
                return String(localized: "Dictation")
            case .setup:
                return String(localized: "Setup")
            case .devices, .permissions, .appearance:
                return rawValue.capitalized
            }
        }

        var icon: MaxIcon {
            if let catalogItem {
                return catalogItem.icon
            }
            switch self {
            case .dictation:
                return .microphone
            case .setup:
                return .settings
            case .devices, .permissions, .appearance:
                return .settings
            }
        }
    }

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                SwiftUI.Section {
                    ForEach([Section.devices, .permissions, .appearance]) { section in
                        sidebarRow(section)
                    }
                }
                SwiftUI.Section {
                    ForEach([Section.dictation, .setup]) { section in
                        sidebarRow(section)
                    }
                }
            }
            .navigationSplitViewColumnWidth(min: 180, ideal: 200)
        } detail: {
            detail
                .frame(minWidth: 475, idealWidth: 540)
        }
        .frame(minWidth: 700, minHeight: 460)
        .task { await refresh() }
    }

    private func sidebarRow(_ section: Section) -> some View {
        Label {
            Text(verbatim: section.title)
        } icon: {
            section.icon.image
        }
        .accessibilityIdentifier("settings-section-\(section.rawValue)")
        .tag(section)
    }

    /// Appearance is the shared screen with its own live preview; every
    /// other section is a grouped form.
    @ViewBuilder
    private var detail: some View {
        if selection == .appearance {
            AppearanceSettingsScreen()
        } else {
            Form {
                detailSection
            }
            .formStyle(.grouped)
        }
    }

    @ViewBuilder
    private var detailSection: some View {
        switch selection {
        case .devices:
            Section {
                MacDevicesSection()
            }
        case .permissions:
            Section {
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
        case .appearance:
            EmptyView()
        case .dictation:
            Section {
                Picker("Language", selection: $dictationLocale) {
                    Text("Turkish").tag("tr-TR")
                    Text("English").tag("en-US")
                }
                .pickerStyle(.segmented)
                Text("Max turns your speech into text on this device.")
                    .foregroundStyle(.secondary)
            }
        case .setup:
            Section {
                Text("The welcome window lists the grants Max needs and the dictation model.")
                    .foregroundStyle(.secondary)
                Button("Open onboarding") {
                    openWindow(id: "onboarding")
                }
                .accessibilityHint("Opens the welcome window")
            }
        }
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
