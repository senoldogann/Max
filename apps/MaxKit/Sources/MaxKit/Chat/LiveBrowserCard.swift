import SwiftUI

/// The live browser card: the transcript's last item while this chat's run drives the browser.
///
/// A header with the globe icon, the "Browser" title and the current step, the
/// live frame at the stream's aspect ratio, and an "Open browser" capsule that
/// opens the full sheet on the same shared model. The card shows only while
/// the run is active or waiting; the transcript decides that, this view only
/// renders it. No animated transitions: the card appears and leaves with the
/// transcript's own changes, so Reduce Motion stays still.
public struct LiveBrowserCard: View {
    /// The globe tile in the header: smaller than a list avatar, so the
    /// live frame below stays the card's subject.
    private static let headerTileSize: CGFloat = 48
    let model: LiveViewModel
    /// The current step in words, for example "youtube.com'da geziniyor".
    let stepText: String
    private let managesStream: Bool
    let onOpenBrowser: () -> Void

    public init(
        model: LiveViewModel,
        stepText: String,
        managesStream: Bool = true,
        onOpenBrowser: @escaping () -> Void
    ) {
        self.model = model
        self.stepText = stepText
        self.managesStream = managesStream
        self.onOpenBrowser = onOpenBrowser
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            LiveBrowserView(model: model, managesStream: managesStream)
            ChatCardButton(
                title: "Open browser", fill: .surfaceMuted, ink: .textPrimary, action: onOpenBrowser
            )
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
        )
        .accessibilityIdentifier("live-browser-card")
    }

    /// The header reads as one VoiceOver element, "Browser, <step>", while
    /// the capsule below stays its own button.
    private var header: some View {
        HStack(spacing: 12) {
            MaxIcon.globe.image
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .frame(width: Self.headerTileSize, height: Self.headerTileSize)
                .background(MaxTheme.ColorToken.link.color.opacity(0.15), in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text(localized("Browser", table: "Shared"), style: .rowTitle)
                MaxTheme.verbatim(stepText, style: .rowSubtitle)
                    .lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text("\(browserTitle), \(stepText)"))
    }

    /// The card's title as VoiceOver reads it, resolved once for the label.
    private var browserTitle: String {
        String(localized: localized("Browser", table: "Shared"))
    }
}
