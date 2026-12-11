import SwiftUI
import MaxKit

/// The one header of every settings page and of the report sheet: a centered
/// `sheetTitle` and one 44 pt circle, pinned in a top safe-area inset outside
/// the scroll view, with the system navigation bar hidden.
///
/// The root puts its close circle on the trailing edge; a pushed page puts its back
/// circle on the leading edge. Both circles dismiss: at the root that closes the sheet,
/// on a pushed page it pops. The bar is hidden the same way on every page and the back
/// button is never hidden separately, so the top inset is identical on the root and on
/// every pushed page and the swipe-back gesture keeps its usual target.
///
/// The header has no fill of its own, like the main chrome: the page's grouped
/// background shows through, and each page softens its scroll view's top edge, so
/// rows fade under the title instead of being cut by a hard line.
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
                slot(for: .leading)
                Spacer(minLength: MaxTheme.Spacing.screenMargin)
                slot(for: .trailing)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    /// The circle on its edge, or an equal empty space on the other edge, so
    /// the title stays centered.
    @ViewBuilder
    private func slot(for edge: HorizontalEdge) -> some View {
        if edge == buttonEdge {
            SettingsHeaderCircle(icon: buttonIcon, label: buttonLabel) { dismiss() }
        } else {
            Color.clear.frame(
                width: MaxTheme.Spacing.chromeButtonSize,
                height: MaxTheme.Spacing.chromeButtonSize
            )
        }
    }
}

/// The header's close or back circle: the sheet circle of `docs/design.md`, filled
/// with `groupedSurface` so it stands off the grouped page in dark mode too.
private struct SettingsHeaderCircle: View {
    let icon: MaxIcon
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(
                    width: MaxTheme.Spacing.chromeButtonSize,
                    height: MaxTheme.Spacing.chromeButtonSize
                )
                .background(MaxTheme.ColorToken.groupedSurface.color, in: Circle())
                .overlay {
                    Circle().strokeBorder(MaxTheme.ColorToken.groupedSeparator.color, lineWidth: 1)
                }
                .shadow(
                    color: .black.opacity(MaxTheme.Shadow.circleOpacity),
                    radius: MaxTheme.Shadow.circleRadius,
                    y: MaxTheme.Shadow.circleY
                )
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(label)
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
