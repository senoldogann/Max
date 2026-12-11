import AVFoundation
import Combine
import ImageIO
import SwiftUI

/// The round Max avatar playing the clip for its state, by the rules in `docs/avatar-motion.md`.
///
/// Pass the state from `resolveAvatarState(_:)`; the view holds each state for the minimum dwell,
/// crossfades between clips over the static master frame, and pauses video in the background or
/// under Reduce Motion, where it shows the master frame with the state's accent dot instead.
/// When a reaction (a clip that does not loop) has played, `onReactionFinished` gets its state so
/// the caller can drop it from `AvatarSnapshot.pendingReactions`.
public struct AvatarView: View {
    private let target: AvatarState
    private let size: CGFloat
    /// The disc behind the mascot, from Appearance settings; nil is the
    /// original full-bleed circle. The master frame and clips are opaque,
    /// so with a disc the mascot insets and the color shows as a ring.
    private let background: Color?
    private let onReactionFinished: (AvatarState) -> Void

    @State private var displayed: AvatarState
    @State private var shownSince: Date = .distantPast
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme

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
        scenePhase == .active && !reduceMotion
    }

    public var body: some View {
        ZStack {
            if let background {
                Circle().fill(background)
            }
            mascot
                .padding(background == nil ? 0 : size * 0.07)
        }
        .frame(width: size, height: size)
        // No clip here: the disc is a circle already and the mascot clips itself, so the
        // avatar over scrolling content costs one circular clip, not two.
        .overlay {
            if colorScheme == .dark {
                Circle().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
        }
        .overlay(alignment: .bottomTrailing) {
            if !playsVideo {
                Circle()
                    .fill(displayed.accent.color)
                    .frame(width: size * 0.15, height: size * 0.15)
            }
        }
        .task(id: target) { await follow(target) }
        .task(id: StillReaction(state: displayed, playsVideo: playsVideo)) { await finishStillReaction() }
        .accessibilityElement()
        .accessibilityLabel(Text(verbatim: "Max"))
        .accessibilityValue(Text(verbatim: displayed.spokenLabel))
    }

    /// The master frame with the state's clip crossfaded over it.
    private var mascot: some View {
        ZStack {
            AvatarMaster.image
                .resizable()
                .scaledToFill()
            if playsVideo {
                AvatarClipView(state: displayed, onFinished: onReactionFinished)
                    .id(displayed)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: displayed)
        .clipShape(Circle())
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

    @State private var clip: AvatarClipPlayer?

    var body: some View {
        ZStack {
            if let clip {
                AvatarPlayerLayerView(player: clip.player)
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
        }
    }
}

/// The static master frame every clip starts and ends on, at the size the avatar draws it
/// (see `AvatarMedia.masterImageName`). Decoded once, when first shown, rather than lazily
/// on a later draw.
@MainActor
enum AvatarMaster {
    static let image: Image = {
        guard let url = Bundle.module.url(forResource: AvatarMedia.masterImageName, withExtension: "jpg") else {
            preconditionFailure("MaxKit is missing \(AvatarMedia.masterImageName).jpg")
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
