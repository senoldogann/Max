#if os(iOS)
import SwiftUI

/// The mini player: the run's live picture floating over the chat while its
/// in-chat card is scrolled out of view, so the same picture never shows
/// twice. The chat screen decides when it shows (`showsLiveMiniPlayer`);
/// this view only renders it and keeps its stream owned while it floats.
///
/// 184 pt wide with a 16 pt radius, a "Live" badge with a `statusGreen`
/// dot, and the current step as a 13 pt caption. The owner drags it freely
/// anywhere in `bounds` — the safe area above the composer — and it stays
/// where it is dropped, remembered per device. One tap shows the maximize
/// button, a double tap opens the full viewer, and the chevron-down folds
/// it to a 44 pt "Live" pill that drags the same way and expands on tap.
/// The Dot viewer's mini player is the reference
/// (senoldogann/Dot `ios/Next/Watch/RunLive.swift`), restyled to Max's
/// tokens and to free dragging instead of Dot's two sides.
public struct LiveMiniPlayer: View {
    let kind: LiveWatchKind
    let browser: LiveViewModel?
    let desktop: DesktopLiveViewModel?
    /// The current step in words, for example "Browsing example.com".
    let caption: String
    /// The area the player may float in: the safe area above the composer,
    /// in the chat screen's coordinates.
    let bounds: CGRect
    let onOpen: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase
    /// The open drawer covers the player; its root element and its leaf
    /// buttons leave the accessibility tree one by one, not only with the
    /// overlay around them (task 656).
    @Environment(\.maxIsBehindDrawer) private var isBehindDrawer
    /// Folded to the pill, remembered per device like the position.
    @AppStorage("liveMiniFolded") private var folded = false
    /// Where the owner dropped it, as fractions of the bounds so a rotation
    /// or a different chat keeps the same corner; -1 until first dragged.
    @AppStorage("liveMiniOriginX") private var storedOriginX = -1.0
    @AppStorage("liveMiniOriginY") private var storedOriginY = -1.0
    @State private var dragTranslation: CGSize = .zero
    /// The one stream this player owns: registered once, handed back once,
    /// and a run switching from the browser to the Mac hands the old
    /// stream back instead of holding both.
    @State private var lease = LiveMiniStreamLease()
    /// The register and unregister calls in order, so a stop's socket close
    /// never lands on the stream started after it.
    @State private var streamWork: Task<Void, Never>?
    @State private var showsMaximize = false
    /// The pill's measured size, for clamping; the design's 44 pt tall.
    @State private var pillSize = CGSize(width: 104, height: LiveMiniPlayerMetrics.pillHeight)

    public init(
        kind: LiveWatchKind,
        browser: LiveViewModel?,
        desktop: DesktopLiveViewModel?,
        caption: String,
        bounds: CGRect,
        onOpen: @escaping () -> Void
    ) {
        self.kind = kind
        self.browser = browser
        self.desktop = desktop
        self.caption = caption
        self.bounds = bounds
        self.onOpen = onOpen
    }

    /// The player's size in its current shape.
    private var size: CGSize {
        folded
            ? pillSize
            : CGSize(
                width: LiveMiniPlayerMetrics.width,
                height: LiveMiniPlayerMetrics.pictureHeight + captionHeight
            )
    }

    /// The caption row under the picture: one 13 pt line with its padding.
    private var captionHeight: CGFloat { 30 }

    /// Where the player sits now: the dropped place (or the default
    /// bottom-trailing corner), plus the drag in flight, always clamped
    /// inside the bounds.
    private var origin: CGPoint {
        let resting: CGPoint
        if storedOriginX >= 0, storedOriginY >= 0 {
            resting = CGPoint(
                x: bounds.minX + storedOriginX * bounds.width,
                y: bounds.minY + storedOriginY * bounds.height
            )
        } else {
            resting = defaultLiveMiniOrigin(size: size, in: bounds)
        }
        return clampedLiveMiniOrigin(
            CGPoint(
                x: resting.x + dragTranslation.width,
                y: resting.y + dragTranslation.height
            ),
            size: size, in: bounds
        )
    }

    public var body: some View {
        Group {
            if folded {
                pill
            } else {
                player
            }
        }
        .frame(width: size.width, height: size.height)
        .position(x: origin.x + size.width / 2, y: origin.y + size.height / 2)
        .gesture(drag)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.2), value: folded)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.2), value: showsMaximize)
        // The player owns its stream while it floats: the card it stands
        // in for may be unloaded from the lazy stack, and the refcounted
        // models keep the picture alive for whoever still shows it.
        // Registered only once the kind's model exists, so a later
        // unregister never releases an owner this player did not add.
        .task(id: streamKey) {
            if hasModel(for: kind) { perform(lease.want(kind)) }
        }
        .onDisappear { perform(lease.release()) }
        // Backgrounding hands the stream back, so capture ends on the Mac
        // while the app is away; coming back owns it again from a fresh
        // key frame. An inactive-to-active change (Control Center, a
        // banner) keeps the one registration instead of adding another.
        .onChange(of: scenePhase) { _, phase in
            guard hasModel(for: kind) else { return }
            perform(lease.scenePhaseChanged(to: phase, kind: kind))
        }
    }

    // MARK: - The player

    private var player: some View {
        VStack(spacing: 0) {
            picture
                .frame(
                    width: LiveMiniPlayerMetrics.width,
                    height: LiveMiniPlayerMetrics.pictureHeight
                )
                .clipped()
                .overlay(alignment: .topLeading) { liveBadge.padding(8) }
                .overlay(alignment: .topTrailing) { foldButton.padding(4) }
                .overlay(alignment: .bottomTrailing) {
                    if showsMaximize {
                        maximizeButton.padding(8)
                    }
                }
            MaxTheme.verbatim(caption, style: .caption)
                .lineLimit(1)
                .truncationMode(.middle)
                .accessibilityHidden(
                    DrawerCoveredControl.liveMiniPlayer.isCovered(drawerOpen: isBehindDrawer)
                )
                .padding(.horizontal, 10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .frame(height: captionHeight)
        }
        .background(MaxTheme.ColorToken.surface.color)
        .clipShape(
            RoundedRectangle(cornerRadius: LiveMiniPlayerMetrics.cornerRadius, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: LiveMiniPlayerMetrics.cornerRadius, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
        .shadow(
            color: .black.opacity(MaxTheme.Shadow.circleOpacity),
            radius: MaxTheme.Shadow.circleRadius, y: MaxTheme.Shadow.circleY
        )
        .contentShape(
            RoundedRectangle(cornerRadius: LiveMiniPlayerMetrics.cornerRadius, style: .continuous)
        )
        .onTapGesture(count: 2) { onOpen() }
        .onTapGesture(count: 1) { showsMaximize.toggle() }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text("\(liveTitle), \(caption)"))
        .accessibilityAction(named: Text(localized("Open full screen", table: "Live"))) { onOpen() }
        .accessibilityHidden(
            DrawerCoveredControl.liveMiniPlayer.isCovered(drawerOpen: isBehindDrawer)
        )
        .accessibilityIdentifier("live-mini-player")
    }

    /// The picture itself, without the card's caption and controls: the
    /// newest browser frame, or the desktop's display layer. A placeholder
    /// tile until the first frame lands.
    @ViewBuilder
    private var picture: some View {
        switch kind {
        case .browser:
            if let image = browser?.latestFrameImage {
                Image(image, scale: 1, label: Text(localized("Browser", table: "Shared")))
                    .resizable()
                    .scaledToFill()
                    .accessibilityHidden(true)
            } else {
                placeholder(icon: .globe)
            }
        case .desktop:
            if let desktop {
                DesktopDisplayLayerView(
                    layer: desktop.displayLayer, aspectRatio: desktop.streamAspectRatio
                )
                    .accessibilityHidden(true)
            } else {
                placeholder(icon: .monitor)
            }
        }
    }

    private func placeholder(icon: MaxIcon) -> some View {
        MaxTheme.ColorToken.surfaceMuted.color
            .overlay {
                icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            .accessibilityHidden(true)
    }

    /// The "Live" badge: a `statusGreen` dot and the word, on a `surface`
    /// capsule so it reads over any picture in both appearances.
    private var liveBadge: some View {
        HStack(spacing: 5) {
            Circle()
                .fill(MaxTheme.ColorToken.statusGreen.color)
                .frame(width: 8, height: 8)
            MaxTheme.text(localized("Live", table: "Live"), style: .caption, color: .textPrimary)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .accessibilityHidden(true)
    }

    private var liveTitle: String {
        String(localized: localized("Live", table: "Live"))
    }

    /// Folds the player to the pill. The 44 pt target sits in the corner;
    /// the glyph's own circle is smaller, over the picture.
    private var foldButton: some View {
        Button {
            folded = true
            showsMaximize = false
        } label: {
            MaxIcon.collapse.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 18, height: 18)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: 30, height: 30)
                .background(MaxTheme.ColorToken.surface.color, in: Circle())
                .frame(
                    width: MaxTheme.Spacing.minTouchTarget,
                    height: MaxTheme.Spacing.minTouchTarget,
                    alignment: .topTrailing
                )
                .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text(localized("Hide the live picture", table: "Live")))
        .accessibilityHidden(
            DrawerCoveredControl.liveMiniFold.isCovered(drawerOpen: isBehindDrawer)
        )
        .accessibilityIdentifier("live-mini-fold")
    }

    /// Shown by one tap on the player: opens the full viewer, the same
    /// place a double tap goes.
    private var maximizeButton: some View {
        Button(action: onOpen) {
            MaxIcon.maximize.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 18, height: 18)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: 36, height: 36)
                .maxRaisedSurface(Circle(), fill: .surface, border: .separator)
                .contentShape(Circle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text(localized("Open full screen", table: "Live")))
        .accessibilityHidden(
            DrawerCoveredControl.liveMiniMaximize.isCovered(drawerOpen: isBehindDrawer)
        )
        .accessibilityIdentifier("live-mini-maximize")
    }

    // MARK: - The pill

    /// The player folded: a 44 pt "Live" pill. A tap expands it; it drags
    /// like the player.
    private var pill: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(MaxTheme.ColorToken.statusGreen.color)
                .frame(width: 8, height: 8)
            MaxTheme.text(localized("Live", table: "Live"), style: .namePill)
            MaxIcon.collapse.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
        }
        .padding(.horizontal, 14)
        .frame(height: LiveMiniPlayerMetrics.pillHeight)
        .maxRaisedSurface(Capsule(), fill: .surface, border: .separator)
        .contentShape(Capsule())
        .onGeometryChange(for: CGSize.self, of: { $0.size }) { measured in
            if measured != pillSize { pillSize = measured }
        }
        .onTapGesture { folded = false }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(localized("Show the live picture", table: "Live")))
        .accessibilityAddTraits(.isButton)
        .accessibilityHidden(
            DrawerCoveredControl.liveMiniPill.isCovered(drawerOpen: isBehindDrawer)
        )
        .accessibilityIdentifier("live-mini-pill")
    }

    // MARK: - Dragging and the stream

    /// Free dragging: the player follows the finger, clamped to the
    /// bounds, and the dropped place is remembered per device.
    private var drag: some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in dragTranslation = value.translation }
            .onEnded { _ in
                let dropped = origin
                dragTranslation = .zero
                guard bounds.width > 0, bounds.height > 0 else { return }
                storedOriginX = (dropped.x - bounds.minX) / bounds.width
                storedOriginY = (dropped.y - bounds.minY) / bounds.height
            }
    }

    /// The picture and whether its model exists yet: the stream task runs
    /// again when either changes.
    private var streamKey: String {
        "\(kind.rawValue)-\(hasModel(for: kind))"
    }

    private func hasModel(for kind: LiveWatchKind) -> Bool {
        switch kind {
        case .browser: return browser != nil
        case .desktop: return desktop != nil
        }
    }

    /// Runs the lease's steps on the shared models, after any still in
    /// flight, so registers and unregisters reach them in order.
    private func perform(_ steps: [LiveMiniStreamLease.Step]) {
        guard !steps.isEmpty else { return }
        let previous = streamWork
        let browser = browser
        let desktop = desktop
        streamWork = Task {
            await previous?.value
            for step in steps {
                switch step {
                case .register(.browser): await browser?.start()
                case .register(.desktop): await desktop?.start()
                case .unregister(.browser): await browser?.stop()
                case .unregister(.desktop): await desktop?.stop()
                }
            }
        }
    }
}
#endif
