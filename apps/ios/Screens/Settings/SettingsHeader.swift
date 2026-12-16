import SwiftUI
import MaxKit

/// The one header of every settings page and of the report sheet: a centered
/// `sheetTitle` and one 44 pt circle, pinned in a top safe-area bar outside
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
/// rows fade under the title instead of being cut by a hard line. That fade only
/// draws under a safe-area bar, never under a plain inset, which is why the header
/// is a bar: as an inset it left the content hard under the title.
private struct SettingsHeader: ViewModifier {

    let title: String
    let buttonIcon: MaxIcon
    let buttonLabel: String
    let buttonEdge: HorizontalEdge

    @Environment(\.dismiss) private var dismiss
    /// The scheme this page draws in. The bar hands it to its own content: a bar
    /// hosts that content apart from the page, and after a system switch under a
    /// scrolled page it kept the old scheme, so a dark title, a dark back circle
    /// and a dark fade band sat on a light page (task 217). The id gives the
    /// content a fresh identity on a switch, so the colours resolve again.
    @Environment(\.colorScheme) private var colorScheme

    func body(content: Content) -> some View {
        content
            .safeAreaBar(edge: .top, spacing: 0) {
                header
                    .environment(\.colorScheme, colorScheme)
                    .id(colorScheme)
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

/// The header's close or back circle: the sheet circle of `docs/design/spacing.md`,
/// glass over the grouped page, falling back to `groupedSurface` so it
/// stands off the page in dark mode too.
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
                .maxGlassSurface(Circle(), fill: .groupedSurface, border: .groupedSeparator)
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
