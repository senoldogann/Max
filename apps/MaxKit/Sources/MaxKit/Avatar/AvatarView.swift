import AVFoundation
import Combine
import ImageIO
import SwiftUI

/// The Max avatar playing the transparent clip for its state, by the rules in `docs/avatar-motion.md`.
///
/// Pass the state from `resolveAvatarState(_:)`; the view holds each state for the minimum dwell,
/// crossfades between clips, and pauses video in the background or under Reduce Motion, where it
/// shows the still with the state's accent dot instead. The view takes `size` square in layout,
/// but the clip frame is larger (`AvatarFraming`) and is never clipped, so a jump, a ring or a
/// sparkle draws past the square instead of being cut.
/// When a reaction (a clip that does not loop) has played, `onReactionFinished` gets its state so
/// the caller can drop it from `AvatarSnapshot.pendingReactions`.
public struct AvatarView: View {
    private let target: AvatarState
    private let size: CGFloat
    /// The disc behind the mascot, from Appearance settings; nil shows the
    /// mascot alone. The clips and the still are transparent, so the disc
    /// shows behind and around the elf, which sits smaller inside it.
    private let background: Color?
    private let onReactionFinished: (AvatarState) -> Void

    @State private var displayed: AvatarState
    @State private var shownSince: Date = .distantPast
    /// The state whose clip has its first frame on screen; the still shows while there is none.
    @State private var readyClip: AvatarState?
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme
    @State private var lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
    /// False while the Mac window is minimized or fully occluded; always
    /// true on iPhone, where the scene phase already says it.
    @State private var windowIsVisible = true
    /// The idle clip has looped its two rounds and settled to the still.
    @State private var idleHasSettled = false

    public init(
        state: AvatarState,
        size: CGFloat,
        background: Color? = nil,
        onReactionFinished: @escaping (AvatarState) -> Void
    ) {
        target = state
        self.size = size
        self.background = background
        self.onReactionFinished = onReactionFinished
        _displayed = State(initialValue: state)
    }

    private var playsVideo: Bool {
        avatarPlaysVideo(conditions(idleHasSettled: idleHasSettled))
    }

    private func conditions(idleHasSettled: Bool) -> AvatarPlaybackConditions {
        AvatarPlaybackConditions(
            sceneIsActive: scenePhase == .active,
            reduceMotion: reduceMotion,
            lowPowerMode: lowPowerMode,
            windowIsVisible: windowIsVisible,
            idleHasSettled: idleHasSettled
        )
    }

    private var clipFrame: AvatarClipFrame {
        AvatarFraming.clipFrame(
            size: size,
            elfShare: background == nil ? AvatarFraming.bareElfShare : AvatarFraming.discElfShare
        )
    }

    public var body: some View {
        let clipFrame = clipFrame
        ZStack {
            if let background {
                Circle()
                    .fill(background)
                    .overlay {
                        if colorScheme == .dark {
                            Circle().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                        }
                    }
            }
            mascot
                .frame(width: clipFrame.side, height: clipFrame.side)
                .offset(clipFrame.offset)
                .allowsHitTesting(false)
        }
        // Nothing clips the mascot: the clip frame overhangs this square on purpose.
        .frame(width: size, height: size)
        .overlay(alignment: .bottomTrailing) {
            if !playsVideo {
                Circle()
                    .fill(displayed.accent.color)
                    .frame(width: size * 0.15, height: size * 0.15)
            }
        }
        .task(id: target) { await follow(target) }
        .task(id: IdleSettle(state: displayed, canPlay: avatarPlaysVideo(conditions(idleHasSettled: false)))) {
            await settleIdle()
        }
        .onReceive(
            NotificationCenter.default.publisher(for: Notification.Name.NSProcessInfoPowerStateDidChange)
        ) { _ in
            lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
        }
        .background {
            #if os(macOS)
                AvatarWindowVisibility { visible in windowIsVisible = visible }
            #endif
        }
        .task(id: StillReaction(state: displayed, playsVideo: playsVideo)) { await finishStillReaction() }
        .accessibilityElement()
        .accessibilityLabel(Text(verbatim: "Max"))
        .accessibilityValue(Text(verbatim: displayed.spokenLabel))
    }

    /// The state's clip, with the still in its place until a clip has a frame to show. The clips
    /// are transparent, so the still never stays under a playing clip: it would show through.
    private var mascot: some View {
        ZStack {
            if !playsVideo || readyClip == nil {
                AvatarStill.image
                    .resizable()
                    .scaledToFit()
            }
            if playsVideo {
                AvatarClipView(state: displayed, onFinished: onReactionFinished) { state, ready in
                    if ready {
                        readyClip = state
                    } else if readyClip == state {
                        readyClip = nil
                    }
                }
                .id(displayed)
                .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: displayed)
    }

    /// Moves the displayed state toward the target, waiting out the dwell when it applies.
    private func follow(_ target: AvatarState) async {
        while !Task.isCancelled {
            switch nextAvatarTransition(displayed: displayed, shownSince: shownSince, target: target, now: .now) {
            case .keep:
                return
            case .show(let state):
                displayed = state
                shownSince = .now
                return
            case .holdUntil(let date):
                do {
                    try await Task.sleep(for: .seconds(date.timeIntervalSinceNow))
                } catch {
                    return  // Cancelled because the target changed; the next task takes over.
                }
            }
        }
    }

    /// A reaction shown as a still frame has no clip end, so it finishes after the dwell.
    private func finishStillReaction() async {
        guard !playsVideo, !displayed.loops else { return }
        let state = displayed
        do {
            try await Task.sleep(for: .seconds(avatarMinimumDwell))
        } catch {
            return  // Cancelled because the state or playback changed.
        }
        onReactionFinished(state)
    }

    /// The idle clip loops twice, then settles to the still until the state
    /// changes; a clip nobody is watching is a decode nobody needs.
    private func settleIdle() async {
        idleHasSettled = false
        guard displayed == .idle, avatarPlaysVideo(conditions(idleHasSettled: false)) else { return }
        do {
            try await Task.sleep(for: .seconds(avatarIdleSettleSeconds))
        } catch {
            return  // Cancelled because the state or playback changed.
        }
        idleHasSettled = true
    }
}

/// The identity of the idle-settle timer.
private struct IdleSettle: Equatable {
    let state: AvatarState
    let canPlay: Bool
}

/// The identity of the still-reaction timer.
private struct StillReaction: Equatable {
    let state: AvatarState
    let playsVideo: Bool
}

/// One state's clip, taken from the shared players when it appears and handed back when it
/// goes, so a tab switch pauses and resumes a looping clip instead of rebuilding its player.
private struct AvatarClipView: View {
    let state: AvatarState
    let onFinished: (AvatarState) -> Void
    /// Whether this state's clip has a frame on screen.
    let onReady: (AvatarState, Bool) -> Void

    @State private var clip: AvatarClipPlayer?

    var body: some View {
        ZStack {
            if let clip {
                AvatarPlayerLayerView(player: clip.player) { ready in onReady(state, ready) }
                if let item = clip.oneShotItem {
                    Color.clear
                        .onReceive(
                            NotificationCenter.default.publisher(for: AVPlayerItem.didPlayToEndTimeNotification, object: item)
                        ) { _ in onFinished(state) }
                }
            }
        }
        .onAppear {
            clip = AvatarClipPlayers.shared.acquire(state)
        }
        .onDisappear {
            if let clip {
                AvatarClipPlayers.shared.release(clip, state: state)
            }
            clip = nil
            onReady(state, false)
        }
    }
}

/// The transparent still every clip starts and ends on, framed like the clips (see
/// `AvatarMedia.stillImageName`). Decoded once, when first shown, rather than lazily on a
/// later draw.
@MainActor
enum AvatarStill {
    static let image: Image = {
        guard let url = Bundle.module.url(forResource: AvatarMedia.stillImageName, withExtension: "png") else {
            preconditionFailure("MaxKit is missing \(AvatarMedia.stillImageName).png")
        }
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
            let image = CGImageSourceCreateImageAtIndex(
                source, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
            )
        else {
            preconditionFailure("MaxKit cannot decode \(url.lastPathComponent)")
        }
        return Image(decorative: image, scale: 1)
    }()
}

#Preview("States") {
    let columns = [GridItem(.adaptive(minimum: 100))]
    ScrollView {
        LazyVGrid(columns: columns, spacing: 16) {
            ForEach(AvatarState.allCases, id: \.self) { state in
                VStack {
                    AvatarView(state: state, size: MaxTheme.Spacing.avatarSize) { _ in }
                    Text(state.rawValue).font(.caption)
                }
            }
        }
        .padding()
    }
}
