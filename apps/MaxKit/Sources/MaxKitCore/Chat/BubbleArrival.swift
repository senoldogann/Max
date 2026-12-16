import Foundation

/// Whether a chat bubble plays its arrival pop, and how soft that pop
/// is (task 907, owner problem report 12297d28 part 2).
///
/// Only a reply that completes live in the open chat pops: it lands
/// from a slight scale-down with a light spring and a fade, under
/// 300 ms. History loaded on open, a bubble scrolled back into view,
/// a re-render and a reply still streaming never animate — the
/// collecting reply stays hidden until its run ends, so the pop runs
/// once, on completion — and Reduce Motion shows the bubble at rest
/// at once, with no fade. Pure: the view reports the three facts,
/// this decides.
package enum BubbleArrival {
    /// The scale a live bubble starts from; close to 1, so the landing
    /// reads as a soft pop rather than a zoom.
    package static let startingScale = 0.92
    /// The opacity a live bubble starts from, so it fades in as it
    /// settles instead of appearing from nothing.
    package static let startingOpacity = 0.35
    /// The spring's nominal duration, under the 300 ms budget.
    package static let durationSeconds = 0.28
    /// The spring's bounce: a light overshoot, never a wobble.
    package static let bounce = 0.18
    /// How long the screen waits after an arrival reports done before
    /// marking the reply as shown, so the mark cannot cut the pop
    /// short; just past the spring's duration.
    package static let markDelayMilliseconds = 300
    /// How long a live completion waits to be seen before it counts
    /// as history: a reply that completes while the owner reads
    /// scrolled up never pops when they scroll back down to it.
    package static let appearanceWindowMilliseconds = 2000

    /// Whether the bubble animates from its pre-arrival pose now.
    /// `isLiveArrival` is the screen's word that this reply just
    /// completed here; `alreadyArrived` is the bubble's own memory
    /// that it has landed, so a re-render never re-runs the pop.
    package static func shouldAnimate(
        isLiveArrival: Bool, reduceMotion: Bool, alreadyArrived: Bool
    ) -> Bool {
        isLiveArrival && !reduceMotion && !alreadyArrived
    }
}
