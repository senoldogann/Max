import SwiftUI
import MaxKit

/// The profile sheet's Live view segment: a Browser card and a Desktop
/// card, each compact until a picture is available. Nothing streams until
/// the owner asks: "Open browser" opens the shared browser in its sheet,
/// and closing that sheet stops it (`LiveBrowserView` stops its model when
/// it disappears). "Show desktop" starts the Mac's desktop stream in place
/// of the compact state; "Stop", leaving the segment or closing the sheet stops
/// it the same way, so capture ends on the Mac.
///
/// A short engine restart closes neither: while the app is offline the
/// profile keeps this segment with what it has open (`LiveOfflineHold`),
/// each stream keeps retrying with its backoff and shows that it is
/// reconnecting, and when maxd is back a stream that ended meanwhile
/// opens again.
struct LiveViewSegment: View {

    /// Where the desktop card is: a preview, starting, the live stream, or
    /// a stream that could not start.
    private enum DesktopStream {
        case preview
        case connecting
        case live(DesktopLiveViewModel)
        case failed
    }

    let client: MaxClient
    /// The app's connection, so a return from offline resumes the streams.
    let phase: LiveConnectionPhase
    /// What this segment has open, for the profile's offline decision.
    @Binding var open: LiveOpenSurfaces

    @State private var liveBrowser: LiveViewModel?
    @State private var browserFailed = false
    @State private var desktop: DesktopStream = .preview

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                browserCard
                BrowserTeachView(client: client)
                desktopCard
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .sheet(item: $liveBrowser) { model in
            ChatBrowserSheet(model: model)
        }
        .onChange(of: openSurfaces, initial: true) { _, surfaces in open = surfaces }
        .onChange(of: phase) { previous, current in
            guard LiveOfflineHold.resumes(from: previous, to: current, open: openSurfaces) else {
                return
            }
            Task { await resumeStreams() }
        }
    }

    /// The streams the owner has open: the browser sheet, and the desktop
    /// card once it is starting or live.
    private var openSurfaces: LiveOpenSurfaces {
        var surfaces: LiveOpenSurfaces = []
        if liveBrowser != nil { surfaces.insert(.browser) }
        switch desktop {
        case .connecting, .live: surfaces.insert(.desktop)
        case .preview, .failed: break
        }
        return surfaces
    }

    /// maxd is back after being offline: each open stream that ended
    /// while it was away opens again on the same model.
    private func resumeStreams() async {
        await liveBrowser?.resumeAfterReconnect()
        if case .live(let model) = desktop {
            await model.resumeAfterReconnect()
        }
    }

    // MARK: - Cards

    private var browserCard: some View {
        LiveCard(
            title: "Browser", icon: .globe, surface: "browser",
            status: browserFailed ? "Live view couldn’t start." : (liveBrowser == nil ? "Not running" : nil)
        ) {
            if browserFailed {
                retryButton(surface: "browser") { Task { await openBrowser() } }
            } else {
                LiveCapsule(title: "Open browser", icon: .maximize) {
                    Task { await openBrowser() }
                }
                .accessibilityIdentifier("profile-live-browser-start")
            }
        } detail: {
            EmptyView()
        }
    }

    private var desktopCard: some View {
        LiveCard(title: "Desktop", icon: .monitor, surface: "desktop", status: desktopStatus) {
            switch desktop {
            case .preview:
                LiveCapsule(title: "Show desktop", icon: .maximize) {
                    Task { await showDesktop() }
                }
                .accessibilityIdentifier("profile-live-desktop-start")
            case .connecting:
                ProgressView()
                    .accessibilityHidden(true)
            case .live:
                LiveCapsule(title: "Stop", icon: nil) { desktop = .preview }
                    .accessibilityIdentifier("profile-live-desktop-stop")
            case .failed:
                retryButton(surface: "desktop") { Task { await showDesktop() } }
            }
        } detail: {
            if case .live(let model) = desktop {
                LiveDesktopView(model: model)
            }
        }
    }

    private var desktopStatus: LocalizedStringResource? {
        switch desktop {
        case .preview: "Not running"
        case .connecting: "Connecting to your Mac…"
        case .live: nil
        case .failed: "Live view couldn’t start."
        }
    }

    private func retryButton(surface: String, action: @escaping () -> Void) -> some View {
        LiveCapsule(title: "Try again", icon: nil, action: action)
            .accessibilityIdentifier("profile-live-\(surface)-retry")
    }

    // MARK: - Starting

    private func openBrowser() async {
        guard liveBrowser == nil else { return }
        guard let model = await client.makeChatLiveView() else {
            browserFailed = true
            return
        }
        browserFailed = false
        liveBrowser = model
    }

    private func showDesktop() async {
        desktop = .connecting
        guard let model = await client.makeDesktopLiveView() else {
            desktop = .failed
            return
        }
        desktop = .live(model)
    }
}

/// A surface's label and control form a compact row. Only a live picture
/// or a meaningful status adds content below it.
private struct LiveCard<Control: View, Detail: View>: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    let title: LocalizedStringResource
    let icon: MaxIcon
    let surface: String
    let status: LocalizedStringResource?
    @ViewBuilder let control: () -> Control
    @ViewBuilder let detail: () -> Detail

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            let layout = dynamicTypeSize.isAccessibilitySize
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                : AnyLayout(HStackLayout(spacing: 8))
            layout {
                HStack(spacing: 8) {
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 20, height: 20)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .frame(width: 40, height: 40)
                        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        MaxTheme.text(title, style: .rowTitle).accessibilityAddTraits(.isHeader)
                        if let status { MaxTheme.text(status, style: .rowSubtitle) }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                control()
            }
            detail()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.compactCard, style: .continuous)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("profile-live-\(surface)-card")
    }
}

/// A muted capsule with a 44 pt touch target.
private struct LiveCapsule: View {
    let title: LocalizedStringResource
    let icon: MaxIcon?
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                MaxTheme.text(title, style: .namePill, color: .textPrimary)
                if let icon {
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, 16)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .overlay { Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1) }
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
    }
}
