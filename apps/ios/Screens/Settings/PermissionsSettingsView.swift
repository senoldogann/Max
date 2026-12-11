import SwiftUI
import MaxKit

/// Settings → Permissions: the Mac's grant status, read-only.
///
/// Loads `client.permissions()` and shows one `surface` card with a
/// 60 pt row per grant. Grants are changed on the Mac, so nothing here
/// asks for or changes a permission. Without a connection it shows the
/// same unavailable view as the other screens.
struct PermissionsSettingsView: View {

    let connection: IOSConnection
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    @State private var permissions: Permissions?
    @State private var failure: String?

    init(connection: IOSConnection, unavailableButton: IOSUnavailableButton?) {
        self.connection = connection
        self.unavailableButton = unavailableButton
    }

    var body: some View {
        content
            .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
            .settingsHeader(
                title: String(localized: "Permissions"),
                buttonIcon: .back,
                buttonLabel: String(localized: "Back"),
                buttonEdge: .leading
            )
            // Reloads when the connection's client changes, so a
            // reconnect tapped on this page loads the grants instead of
            // leaving the spinner up.
            .task(id: connection.token) { await load() }
    }

    @ViewBuilder
    private var content: some View {
        switch connection {
        case .offline(_, let reason), .unavailable(let reason, _):
            IOSUnavailableView(reason: reason, button: unavailableButton)
        case .unpaired:
            IOSUnavailableView(
                reason: String(localized: "Pair this iPhone with Max on your Mac."),
                button: nil
            )
        case .connected:
            if let permissions {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        card(rows: rows(for: permissions))
                        MaxTheme.text(
                            "Grants are changed on the Mac, in System Settings → Privacy & Security.",
                            style: .caption
                        )
                    }
                    .padding(MaxTheme.Spacing.screenMargin)
                }
                .scrollIndicators(.hidden)
            } else if let failure {
                errorView(failure)
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel("Loading permissions")
            }
        }
    }

    private func errorView(_ failure: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.verbatim(failure, style: .body, color: .destructive)
                .textSelection(.enabled)
            Button {
                Task { await load() }
            } label: {
                MaxTheme.text("Try again", style: .body)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.vertical, 10)
                    .background(MaxTheme.ColorToken.surface.color, in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private func load() async {
        guard case .connected(let client, _) = connection else { return }
        do {
            permissions = try await client.permissions()
            failure = nil
        } catch {
            if !Task.isCancelled {
                failure = error.localizedDescription
            }
        }
    }

    /// One row of the card: a grant, its icon and its status.
    private struct Row: Identifiable {
        let id: String
        let title: String
        let subtitle: String?
        let icon: MaxIcon
        let status: PermissionState
    }

    private func rows(for permissions: Permissions) -> [Row] {
        [
            Row(
                id: "accessibility", title: String(localized: "Accessibility"), subtitle: nil,
                icon: .hand, status: permissions.accessibility
            ),
            Row(
                id: "screen-recording", title: String(localized: "Screen Recording"), subtitle: nil,
                icon: .monitor, status: permissions.screenRecording
            ),
        ] + permissions.automation.map { item in
            Row(
                id: "automation:\(item.bundleID)", title: String(localized: "Automation"),
                subtitle: item.bundleID, icon: .zap, status: item.status
            )
        }
    }

    private func card(rows: [Row]) -> some View {
        VStack(spacing: 0) {
            ForEach(rows) { row in
                rowContent(row)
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

    private func rowContent(_ row: Row) -> some View {
        let presentation = permissionStatusPresentation(for: row.status)
        return HStack(spacing: 12) {
            row.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(row.title, style: .body)
                if let subtitle = row.subtitle {
                    MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }
            Spacer(minLength: 8)
            HStack(spacing: 6) {
                if presentation.showsDot {
                    Circle()
                        .fill(presentation.colorToken.color)
                        .frame(
                            width: MaxTheme.Spacing.sectionDotSize,
                            height: MaxTheme.Spacing.sectionDotSize
                        )
                        .accessibilityHidden(true)
                }
                MaxTheme.verbatim(presentation.text, style: .body, color: presentation.colorToken)
            }
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilityLabel(row, presentation: presentation))
    }

    private func accessibilityLabel(
        _ row: Row, presentation: PermissionStatusPresentation
    ) -> String {
        var parts = [row.title]
        if let subtitle = row.subtitle {
            parts.append(subtitle)
        }
        parts.append(presentation.text)
        return parts.joined(separator: ", ")
    }
}
