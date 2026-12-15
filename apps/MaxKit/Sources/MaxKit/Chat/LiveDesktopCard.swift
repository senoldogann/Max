import SwiftUI

/// The live desktop card: the transcript's last item while this chat's run
/// uses the Mac, the desktop twin of `LiveBrowserCard`.
///
/// A header with the monitor icon, the "Desktop" title and the current
/// step, the live picture at the stream's aspect ratio, and an "Open
/// desktop" capsule that opens the full viewer on the same shared model.
/// The card shows only while the run is active or waiting; the transcript
/// decides that, this view only renders it. No animated transitions, so
/// Reduce Motion stays still.
public struct LiveDesktopCard: View {
    /// The monitor tile in the header, the browser card's 48 pt.
    private static let headerTileSize: CGFloat = 48
    let model: DesktopLiveViewModel
    /// The current step in words, for example "Using your Mac".
    let stepText: String
    let onOpenDesktop: () -> Void

    public init(
        model: DesktopLiveViewModel, stepText: String, onOpenDesktop: @escaping () -> Void
    ) {
        self.model = model
        self.stepText = stepText
        self.onOpenDesktop = onOpenDesktop
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            LiveDesktopView(model: model)
            ChatCardButton(
                title: "Open desktop", fill: .surfaceMuted, ink: .textPrimary, action: onOpenDesktop
            )
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
        )
        .accessibilityIdentifier("live-desktop-card")
    }

    /// The header reads as one VoiceOver element, "Desktop, <step>", while
    /// the capsule below stays its own button.
    private var header: some View {
        HStack(spacing: 12) {
            MaxIcon.monitor.image
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .frame(width: Self.headerTileSize, height: Self.headerTileSize)
                .background(MaxTheme.ColorToken.link.color.opacity(0.15), in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text(localized("Desktop", table: "Shared"), style: .rowTitle)
                MaxTheme.verbatim(stepText, style: .rowSubtitle)
                    .lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text("\(desktopTitle), \(stepText)"))
    }

    /// The card's title as VoiceOver reads it, resolved once for the label.
    private var desktopTitle: String {
        String(localized: localized("Desktop", table: "Shared"))
    }
}
