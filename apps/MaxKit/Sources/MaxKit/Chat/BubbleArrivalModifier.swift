import SwiftUI

/// The shared arrival pop for a chat bubble (task 907): a reply that
/// just completed live lands softly — a slight scale-up with a light
/// spring and a fade, under 300 ms — on the iPhone and the Mac alike.
/// `BubbleArrival` decides whether it runs at all: history, a bubble
/// scrolled back into view, a re-render and Reduce Motion all draw at
/// rest. The landed state is the modifier's own, so streaming text
/// updates and re-renders never re-trigger the pop.
struct BubbleArrivalModifier: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var arrived = false

    /// The screen's word that this bubble is a reply that just
    /// completed in the open chat, not history.
    let isLiveArrival: Bool

    func body(content: Content) -> some View {
        let preArrival = BubbleArrival.shouldAnimate(
            isLiveArrival: isLiveArrival, reduceMotion: reduceMotion,
            alreadyArrived: arrived)
        content
            // Centre-anchored: the modifier wraps the full-width
            // column, so a corner anchor would translate a tall
            // reply's far edge by the whole scale difference.
            .scaleEffect(preArrival ? BubbleArrival.startingScale : 1)
            .opacity(preArrival ? BubbleArrival.startingOpacity : 1)
            .onAppear {
                guard !arrived else { return }
                if preArrival {
                    withAnimation(
                        .spring(
                            duration: BubbleArrival.durationSeconds,
                            bounce: BubbleArrival.bounce)
                    ) { arrived = true }
                } else {
                    // History and Reduce Motion land at once, and the
                    // mark keeps a later re-render from popping. A
                    // reply first shown interrupted and only then
                    // completing live is history too: its text was
                    // already on screen to read.
                    arrived = true
                }
            }
    }
}
