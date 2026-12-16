import MaxKitCore
import SwiftUI

/// Miniature plush mascot perched along the top border of the chat
/// composer while the owner types (task 898). It is absent with an
/// empty composer and rises into view once there is text.
///
/// The frame is the clip's full scaled size and nothing clips it: the
/// old 52 pt frame with `.clipped()` and a downward offset cut the
/// 46 pt clip scaled by 1.52 (about 70 pt) down to the top of the
/// head, and the composer surface hid the rest. The caller offsets
/// this view so only its bottom few points sit behind the rim; the
/// face and eyes stay fully above it.
struct ComposerMascotCompanion: View {
    let mode: ComposerMascotMode
    let draftLength: Int

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var positionFraction: Double = 0.22

    /// The clip's unscaled size and the scale that fills its frame.
    private let peekSize: CGFloat = 46
    private let peekScale: CGFloat = 1.52

    /// The full height the scaled clip occupies; the frame matches it
    /// so no ancestor has to clip the mascot to fit.
    static let height: CGFloat = 70

    var body: some View {
        GeometryReader { proxy in
            let width = max(proxy.size.width, 120)
            if mode == .peeking {
                AvatarCompanionClipView(clip: .composerPeek, size: peekSize, scale: peekScale)
                    .frame(width: Self.height, height: Self.height)
                    .offset(x: positionFraction * width - Self.height / 2)
                    .accessibilityElement(children: .ignore)
                    .accessibilityIdentifier("composer-mascot-companion")
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .move(edge: .bottom).combined(with: .opacity)
                    )
            }
        }
        .frame(height: Self.height)
        .allowsHitTesting(false)
        .animation(
            reduceMotion ? nil : .spring(response: 0.42, dampingFraction: 0.78),
            value: mode
        )
        .onChange(of: mode) { _, newMode in
            guard newMode == .peeking else { return }
            glide(to: composerPeekFraction(draftLength: draftLength))
        }
        .onChange(of: draftLength) { _, newLength in
            guard mode == .peeking else { return }
            glide(to: composerPeekFraction(draftLength: newLength))
        }
    }

    private func glide(to target: Double) {
        if reduceMotion {
            positionFraction = target
        } else {
            withAnimation(.spring(response: 0.55, dampingFraction: 0.85)) {
                positionFraction = target
            }
        }
    }
}
