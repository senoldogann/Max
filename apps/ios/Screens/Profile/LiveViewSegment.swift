import SwiftUI
import MaxKit

/// The profile sheet's Live view segment: a Browser card and a Desktop
/// card, each a 16:10 preview with one capsule on it. Nothing streams until
/// the owner asks: "Open browser" opens the shared browser in its sheet,
/// and closing that sheet stops it (`LiveBrowserView` stops its model when
/// it disappears). "Show desktop" starts the Mac's desktop stream in place
/// of the preview; "Stop", leaving the segment or closing the sheet stops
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
        LiveCard(title: "Browser", trailing: nil) {
            if browserFailed {
                failedPreview { Task { await openBrowser() } }
            } else {
                LivePreview(icon: .globe) {
                    LiveCapsule(title: "Open browser", icon: .maximize) {
                        Task { await openBrowser() }
                    }
                }
            }
        }
    }

    private var desktopCard: some View {
        LiveCard(title: "Desktop", trailing: stopButton) {
            switch desktop {
            case .preview:
                LivePreview(icon: .monitor) {
                    LiveCapsule(title: "Show desktop", icon: .maximize) {
                        Task { await showDesktop() }
                    }
                }
            case .connecting:
                LivePreview(icon: nil) {
                    VStack(spacing: 8) {
                        ProgressView()
                        MaxTheme.text("Connecting to your Mac…", style: .caption)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            case .live(let model):
                LiveDesktopView(model: model)
            case .failed:
                failedPreview { Task { await showDesktop() } }
            }
        }
    }

    /// "Stop" in the desktop card's title row while the stream is live.
    private var stopButton: LiveCapsule? {
        guard case .live = desktop else { return nil }
        return LiveCapsule(title: "Stop", icon: nil) { desktop = .preview }
    }

    /// The preview when a live view could not be set up, with a way to try again.
    private func failedPreview(retry: @escaping () -> Void) -> some View {
        LivePreview(icon: nil) {
            VStack(spacing: 12) {
                MaxTheme.text("Live view couldn’t start.", style: .caption)
                    .multilineTextAlignment(.center)
                LiveCapsule(title: "Try again", icon: nil, action: retry)
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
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

/// One live card: a `surface` card with its title row and its preview.
private struct LiveCard<Content: View>: View {
    let title: LocalizedStringResource
    let trailing: LiveCapsule?
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                MaxTheme.text(title, style: .rowTitle)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                if let trailing {
                    trailing
                }
            }
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .padding(.leading, 4)
            content()
        }
        .padding(12)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }
}

/// A 16:10 `surfaceMuted` frame standing in for a live picture, with a
/// hairline border, an optional centered glyph, and what sits on it.
private struct LivePreview<Overlay: View>: View {
    let icon: MaxIcon?
    @ViewBuilder let overlay: () -> Overlay

    var body: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
            .overlay {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .overlay {
                if let icon {
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 32, height: 32)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .accessibilityHidden(true)
                }
            }
            .overlay(alignment: .bottomTrailing) {
                overlay()
                    .padding(12)
            }
            .aspectRatio(16 / 10, contentMode: .fit)
            .frame(maxWidth: .infinity)
    }
}

/// A 44 pt `surface` capsule with a hairline border, so it reads on the
/// muted preview in both appearances: the label, then an optional glyph.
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
            .background(MaxTheme.ColorToken.surface.color, in: Capsule())
            .overlay { Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1) }
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
    }
}
