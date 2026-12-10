import SwiftUI

struct BrowserActivityCard: View {
    let caption: String
    let open: () -> Void

    var body: some View {
        ChatBubbleLane(trailing: false) {
            VStack(alignment: .leading, spacing: 12) {
                header
                ChatCardButton(title: localized("Open browser"), fill: .surface, ink: .textPrimary, action: open)
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
            )
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            MaxIcon.globe.image
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .frame(width: MaxTheme.Spacing.leadingAvatarSize, height: MaxTheme.Spacing.leadingAvatarSize)
                .background(MaxTheme.ColorToken.link.color.opacity(0.15), in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text(localized("Browser"), style: .rowTitle)
                MaxTheme.verbatim(caption, style: .rowSubtitle)
                    .lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The daemon exposes the shared browser, not a run-specific frame. Opening the
/// sheet is explicit; nothing takes screenshots just to render a chat bubble.
public struct ChatBrowserSheet: View {
    @Environment(\.dismiss) private var dismiss
    let model: LiveViewModel

    public init(model: LiveViewModel) {
        self.model = model
    }

    public var body: some View {
        VStack(spacing: 12) {
            HStack {
                MaxTheme.text(localized("Shared browser"), style: .sheetTitle)
                Spacer()
                Button {
                    dismiss()
                } label: {
                    MaxIcon.close.image
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Close browser")))
            }
            LiveBrowserView(model: model)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        #if os(macOS)
            .frame(minWidth: 480, minHeight: 360)
        #else
            .presentationDetents([.large])
        #endif
    }
}
