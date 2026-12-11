import SwiftUI
import MaxKit

/// The profile sheet's Live view segment: a Browser / Desktop picker.
/// Opening the browser is explicit; nothing starts the browser stream
/// until "Open browser" is tapped, and closing the sheet stops it
/// (`LiveBrowserView` stops its model when it disappears). Choosing
/// Desktop shows the Mac's desktop stream in place; switching back to
/// Browser or closing the sheet stops it the same way, so capture ends
/// on the Mac.
struct LiveViewSegment: View {

    let client: MaxClient

    @State private var choice: LiveStreamChoice = .browser
    @State private var liveBrowser: LiveViewModel?
    @State private var liveDesktop: DesktopLiveViewModel?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Picker("Live view", selection: $choice) {
                    MaxTheme.text("Browser", style: .body)
                        .tag(LiveStreamChoice.browser)
                    MaxTheme.text("Desktop", style: .body)
                        .tag(LiveStreamChoice.desktop)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                switch choice {
                case .browser:
                    browserCard
                case .desktop:
                    desktopCard
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .sheet(item: $liveBrowser) { model in
            ChatBrowserSheet(model: model)
        }
        .task(id: choice) {
            if choice == .desktop, liveDesktop == nil {
                liveDesktop = await client.makeDesktopLiveView()
            }
        }
    }

    private var browserCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            header(
                icon: .globe, title: "Browser", subtitle: "Shared browser"
            )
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

    private var desktopCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            header(
                icon: .monitor, title: "Desktop", subtitle: "The Mac's screen, live"
            )
            if let liveDesktop {
                LiveDesktopView(model: liveDesktop)
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
        )
    }

    private func header(
        icon: MaxIcon, title: LocalizedStringResource, subtitle: LocalizedStringResource
    ) -> some View {
        HStack(spacing: 12) {
            icon.image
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
                MaxTheme.text(title, style: .rowTitle)
                MaxTheme.text(subtitle, style: .rowSubtitle)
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
