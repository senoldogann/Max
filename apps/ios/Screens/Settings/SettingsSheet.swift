import SwiftUI
import MaxKit

/// Settings: a centered title with a close circle on the right, then grouped cards
/// of 52 pt rows with a leading outline icon and a trailing chevron.
///
/// The sheet is `groupedBackground` and the cards `groupedSurface`, so the cards stand
/// out in light and dark. See `docs/design.md`, "Settings".
/// Devices, Permissions, Appearance, Dictation and About push their screens, and Privacy pushes
/// its screen once the engine lists `data_export` (Devices, Permissions and Privacy on the
/// connection). Rows for screens that are not built are not listed at all.
///
/// Every page, the root and each pushed page, hides the system navigation bar and pins the
/// same custom header above its scroll view (`settingsHeader`). One header model means the
/// top inset never changes during a push or pop, so nothing jumps once the transition ends,
/// and the title and its circle never scroll away. The custom header, not a system bar with
/// the circle in a toolbar item, is what `docs/design.md` asks for: the 44 pt sheet circles
/// sit in a safe-area inset, because the system toolbar draws its glass capsule behind them
/// and shows a second ring.
struct SettingsSheet: View {

    let connection: IOSConnection
    /// Called after this iPhone unpairs itself in Devices.
    let onUnpaired: () -> Void
    /// The way back the root built for this connection, so the pushed
    /// pages offer the same button as the main screen instead of
    /// deciding again; nil while unpaired or connected.
    let unavailableButton: IOSUnavailableButton?
    /// Problem reports, for the shake toggle, row and counts card.
    let reportCenter: IOSReportCenter
    /// The report row: opens the report sheet from the root.
    let onReportProblem: () -> Void

    /// The engine's optional features, read once when the sheet opens: a row
    /// behind one is listed only when the engine has it. Nil before the answer
    /// and when Max is not reachable, which keeps such a row out.
    @State private var engineFeatures: Set<EngineFeature>?

    init(
        connection: IOSConnection,
        onUnpaired: @escaping () -> Void,
        unavailableButton: IOSUnavailableButton?,
        reportCenter: IOSReportCenter,
        onReportProblem: @escaping () -> Void
    ) {
        self.connection = connection
        self.onUnpaired = onUnpaired
        self.unavailableButton = unavailableButton
        self.reportCenter = reportCenter
        self.onReportProblem = onReportProblem
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: MaxTheme.Spacing.settingsSectionGap) {
                    ForEach(settingsGroups.indices, id: \.self) { index in
                        card(rows: settingsGroups[index])
                    }
                    ReportSettingsCard(
                        center: reportCenter, onReportProblem: onReportProblem
                    )
                    // The kill switch needs a live engine to talk to;
                    // without one there is nothing it could stop.
                    if case .connected(let client, _) = connection {
                        StopEverythingCard(client: client)
                    }
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, MaxTheme.Spacing.screenMargin)
            }
            .scrollIndicators(.hidden)
            .scrollEdgeEffectStyle(.soft, for: .top)
            .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
            .settingsHeader(
                title: String(localized: "Settings"),
                buttonIcon: .close,
                buttonLabel: String(localized: "Close settings"),
                buttonEdge: .trailing
            )
            .keepsSwipeBack()
            .task(id: connection.token) { await loadEngineFeatures() }
            .navigationDestination(for: SettingsItem.self) { item in
                switch item.id {
                case "Appearance":
                    AppearanceSettingsView()
                case "About":
                    AboutSettingsView(connection: connection)
                case "Permissions":
                    PermissionsSettingsView(
                        connection: connection, unavailableButton: unavailableButton
                    )
                case "Devices":
                    DevicesSettingsView(
                        connection: connection,
                        onUnpaired: onUnpaired,
                        unavailableButton: unavailableButton
                    )
                case "Dictation":
                    DictationSettingsView()
                case "Privacy":
                    PrivacySettingsView(
                        connection: connection,
                        onErased: onUnpaired,
                        unavailableButton: unavailableButton
                    )
                default:
                    // The catalog lists only built rows, so no other row can be pushed.
                    EmptyView()
                }
            }
        }
    }

    /// The card the sheet lists: the catalog without the rows this engine has
    /// no route for.
    private var settingsGroups: [[SettingsItem]] {
        SettingsCatalog.groups(for: engineFeatures)
    }

    /// Reads the engine's features once per connection, so a gated row appears
    /// only where the engine has it. Without a live client there is nothing to
    /// ask, and those rows stay out.
    private func loadEngineFeatures() async {
        guard case .connected(let client, _) = connection else {
            engineFeatures = nil
            return
        }
        engineFeatures = await readEngineFeatures(client)
    }

    private func card(rows: [SettingsItem]) -> some View {
        SettingsCard {
            ForEach(rows) { row in
                NavigationLink(value: row) {
                    rowContent(row)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(row.title)
                .accessibilityIdentifier("settings-row-\(row.id.lowercased())")
                if row.id != rows.last?.id {
                    SettingsDivider()
                }
            }
        }
    }

    private func rowContent(_ row: SettingsItem) -> some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            SettingsRowIcon(row.icon)
            MaxTheme.verbatim(row.title, style: .body)
            Spacer(minLength: 8)
            SettingsChevron()
        }
        .settingsRowFrame()
        .contentShape(Rectangle())
    }
}
