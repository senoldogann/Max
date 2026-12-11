import SwiftUI
import MaxKit

/// Settings: a centered title with a close circle on the right, then grouped `surface` cards
/// of 60 pt rows with a leading outline icon and a trailing chevron.
///
/// The sheet is `surfaceMuted`, so the white cards stand out. See `docs/design.md`, "Settings".
/// Appearance and Permissions push their screens (Permissions on the connection); a row with no screen
/// yet pushes a placeholder page.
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

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: MaxTheme.Spacing.sectionGap) {
                    ForEach(SettingsCatalog.groups.indices, id: \.self) { index in
                        card(rows: SettingsCatalog.groups[index])
                    }
                }
                .padding(MaxTheme.Spacing.screenMargin)
            }
            .scrollIndicators(.hidden)
            .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
            .settingsHeader(
                title: String(localized: "Settings"),
                buttonIcon: .close,
                buttonLabel: String(localized: "Close settings"),
                buttonEdge: .trailing
            )
            .keepsSwipeBack()
            .navigationDestination(for: SettingsItem.self) { item in
                switch item.id {
                case "Appearance":
                    AppearanceSettingsView()
                case "Permissions":
                    PermissionsSettingsView(connection: connection)
                case "Devices":
                    DevicesSettingsView(connection: connection, onUnpaired: onUnpaired)
                default:
                    SettingsPlaceholderView(item: item)
                }
            }
        }
    }

    private func card(rows: [SettingsItem]) -> some View {
        VStack(spacing: 0) {
            ForEach(rows) { row in
                NavigationLink(value: row) {
                    rowContent(row)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(row.title)
                if row.id != rows.last?.id {
                    RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
                }
            }
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private func rowContent(_ row: SettingsItem) -> some View {
        HStack(spacing: 12) {
            row.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
            MaxTheme.verbatim(row.title, style: .body)
            Spacer(minLength: 8)
            MaxIcon.disclosure.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                .accessibilityHidden(true)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .contentShape(Rectangle())
    }
}

/// The page a settings row opens until its screen exists: the pinned header carries the
/// row's title, once, above one line.
struct SettingsPlaceholderView: View {

    let item: SettingsItem

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(
                "This screen is not built yet.",
                style: .body,
                color: .textSecondary
            )
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(MaxTheme.Spacing.screenMargin)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
        .settingsHeader(
            title: item.title,
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
        .accessibilityElement(children: .contain)
    }
}

/// The one header of every settings page: a centered `sheetTitle` and one 44 pt circle,
/// pinned in a top safe-area inset outside the scroll view, with the system navigation
/// bar hidden.
///
/// The root puts its close circle on the trailing edge; a pushed page puts its back
/// circle on the leading edge. Both circles dismiss: at the root that closes the sheet,
/// on a pushed page it pops. The bar is hidden the same way on every page and the back
/// button is never hidden separately, so the top inset is identical on the root and on
/// every pushed page and the swipe-back gesture keeps its usual target.
private struct SettingsHeader: ViewModifier {

    let title: String
    let buttonIcon: MaxIcon
    let buttonLabel: String
    let buttonEdge: HorizontalEdge

    @Environment(\.dismiss) private var dismiss

    func body(content: Content) -> some View {
        content
            .safeAreaInset(edge: .top, spacing: 0) {
                header
            }
            .toolbar(.hidden, for: .navigationBar)
    }

    private var header: some View {
        ZStack {
            MaxTheme.verbatim(title, style: .sheetTitle)
                .lineLimit(1)
                .padding(
                    .horizontal,
                    MaxTheme.Spacing.chromeButtonSize + MaxTheme.Spacing.screenMargin
                )
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: 0) {
                if buttonEdge == .leading {
                    button
                } else {
                    Color.clear.frame(
                        width: MaxTheme.Spacing.chromeButtonSize,
                        height: MaxTheme.Spacing.chromeButtonSize
                    )
                }
                Spacer(minLength: MaxTheme.Spacing.screenMargin)
                if buttonEdge == .trailing {
                    button
                } else {
                    Color.clear.frame(
                        width: MaxTheme.Spacing.chromeButtonSize,
                        height: MaxTheme.Spacing.chromeButtonSize
                    )
                }
            }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, MaxTheme.Spacing.screenMargin)
        .padding(.bottom, MaxTheme.Spacing.screenMargin)
        .background {
            MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea(edges: .top)
        }
    }

    private var button: some View {
        CircleIconButton(
            icon: buttonIcon,
            label: buttonLabel,
            diameter: MaxTheme.Spacing.chromeButtonSize
        ) {
            dismiss()
        }
    }
}

extension View {
    /// Pins the shared settings header above this page. See `SettingsHeader`.
    func settingsHeader(
        title: String,
        buttonIcon: MaxIcon,
        buttonLabel: String,
        buttonEdge: HorizontalEdge
    ) -> some View {
        modifier(
            SettingsHeader(
                title: title,
                buttonIcon: buttonIcon,
                buttonLabel: buttonLabel,
                buttonEdge: buttonEdge
            )
        )
    }
}
