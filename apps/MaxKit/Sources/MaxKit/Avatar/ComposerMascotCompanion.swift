import MaxKitCore
import SwiftUI

/// Miniature plush mascot perched along the top border of the chat composer.
struct ComposerMascotCompanion: View {
    let mode: ComposerMascotMode
    let draftLength: Int

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var positionFraction: Double = 0.22
    @State private var facingRight = true
    @State private var isPausedOnRim = false

    private let patrolSize: CGFloat = 42
    private let peekSize: CGFloat = 46

    var body: some View {
        GeometryReader { proxy in
            let width = max(proxy.size.width, 120)
            let xOffset = positionFraction * width - activeSize / 2
            mascotContent
                .frame(width: activeSize, height: activeSize, alignment: .bottom)
                .scaleEffect(x: (mode == .patrolling && !isPausedOnRim && !facingRight) ? -1 : 1, y: 1)
                .offset(x: xOffset, y: verticalOffset)
                .opacity(mode == .hidden ? 0 : 1)
                .animation(.spring(response: 0.42, dampingFraction: 0.78), value: mode)
                .animation(.easeInOut(duration: 0.28), value: isPausedOnRim)
        }
        .frame(height: 52)
        .clipped()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .accessibilityIdentifier("composer-mascot-companion")
        .task(id: mode) { await runModeBehavior() }
        .onChange(of: draftLength) { _, newLength in
            guard mode == .peeking, !reduceMotion else { return }
            withAnimation(.spring(response: 0.55, dampingFraction: 0.85)) {
                positionFraction = composerPeekFraction(draftLength: newLength)
            }
        }
    }

    private var activeSize: CGFloat { mode == .peeking ? peekSize : patrolSize }

    private var verticalOffset: CGFloat {
        switch mode {
        case .hidden: return 56
        case .peeking: return 14
        case .patrolling: return isPausedOnRim ? 14 : 9
        }
    }

    @ViewBuilder
    private var mascotContent: some View {
        switch mode {
        case .hidden:
            EmptyView()
        case .peeking:
            AvatarCompanionClipView(clip: .composerPeek, size: peekSize, scale: 1.52)
        case .patrolling:
            if isPausedOnRim || reduceMotion {
                AvatarCompanionClipView(clip: .composerPeek, size: peekSize, scale: 1.52)
            } else {
                AvatarCompanionClipView(clip: .composerWalk, size: patrolSize, scale: 1.62)
            }
        }
    }

    @MainActor
    private func runModeBehavior() async {
        switch mode {
        case .hidden:
            isPausedOnRim = false
        case .peeking:
            isPausedOnRim = true
            withAnimation(.spring(response: 0.5, dampingFraction: 0.82)) {
                positionFraction = composerPeekFraction(draftLength: draftLength)
            }
        case .patrolling:
            guard !reduceMotion else { isPausedOnRim = true; return }
            while !Task.isCancelled && mode == .patrolling {
                let leg = nextComposerPatrolLeg(
                    from: positionFraction,
                    unitSamplePosition: Double.random(in: 0...1),
                    unitSamplePause: Double.random(in: 0...1)
                )
                facingRight = leg.facingRight
                isPausedOnRim = false
                withAnimation(.easeInOut(duration: leg.travelSeconds)) {
                    positionFraction = leg.targetFraction
                }
                try? await Task.sleep(for: .seconds(leg.travelSeconds))
                guard !Task.isCancelled && mode == .patrolling else { break }
                isPausedOnRim = true
                try? await Task.sleep(for: .seconds(leg.pauseSeconds))
            }
        }
    }
}
