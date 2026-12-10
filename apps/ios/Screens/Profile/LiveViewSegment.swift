import SwiftUI
import MaxKit

/// The profile sheet's Live view segment: the shared browser card.
/// Opening the browser is explicit; nothing starts the live stream
/// until "Open browser" is tapped, and closing the sheet stops it
/// (`LiveBrowserView` stops its model when it disappears).
struct LiveViewSegment: View {

    let client: MaxClient

    @State private var liveBrowser: LiveViewModel?

    var body: some View {
        ScrollView {
            card
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .sheet(item: $liveBrowser) { model in
            ChatBrowserSheet(model: model)
        }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            ChatCardButton(
                title: "Open browser", fill: .surface, ink: .textPrimary
            ) {
                Task { await openBrowser() }
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
        )
    }

    private var header: some View {
        HStack(spacing: 12) {
            MaxIcon.globe.image
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .frame(
                    width: MaxTheme.Spacing.leadingAvatarSize,
                    height: MaxTheme.Spacing.leadingAvatarSize
                )
                .background(MaxTheme.ColorToken.link.color.opacity(0.15), in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text("Browser", style: .rowTitle)
                MaxTheme.text("Shared browser", style: .rowSubtitle)
                    .lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func openBrowser() async {
        guard liveBrowser == nil, let model = await client.makeChatLiveView() else { return }
        liveBrowser = model
    }
}
