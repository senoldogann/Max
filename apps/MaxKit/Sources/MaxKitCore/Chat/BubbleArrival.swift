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

/// What a bubble row decided about its arrival when it mounted
/// (task 922), from the eligibility in the state change that
/// inserted it, never revised: a history row (an interrupted reply
/// already on screen, a bubble scrolled back) stays whole and at
/// rest when it later becomes eligible, instead of retracting into
/// the part reveal; a live row pops and reveals from its first frame.
package enum BubbleArrivalPhase: Equatable, Sendable {
    case live
    case history
}

/// The completion the screen had seen when it opened this chat
/// (task 922). Eligibility derives from this baseline in the same
/// render that inserts the row, not via `onChange` after mounting.
package struct BubbleArrivalBaseline: Equatable, Sendable {
    package let conversationID: String?
    package let completedReplyID: UUID?

    package init(conversationID: String?, completedReplyID: UUID?) {
        self.conversationID = conversationID
        self.completedReplyID = completedReplyID
    }
}

extension BubbleArrival {
    /// The phase a mounting row takes from its eligibility at mount.
    package static func phaseAtMount(isLiveArrival: Bool) -> BubbleArrivalPhase {
        isLiveArrival ? .live : .history
    }

    /// Whether the arrival is still live now: mounted live and
    /// still eligible. A live row the appearance window retired
    /// unseen, or one marked shown when it left the screen, is
    /// history when the owner comes back to it — whole, at rest,
    /// no replayed reveal. A history row is never live, however
    /// eligible it becomes later.
    package static func isLive(
        phase: BubbleArrivalPhase, isLiveArrival: Bool
    ) -> Bool {
        phase == .live && isLiveArrival
    }

    /// Part by part behind the typing dots only while the arrival
    /// is live, never under Reduce Motion.
    package static func showsPartsProgressively(
        phase: BubbleArrivalPhase, isLiveArrival: Bool, reduceMotion: Bool
    ) -> Bool {
        isLive(phase: phase, isLiveArrival: isLiveArrival) && !reduceMotion
    }

    /// A history row becoming eligible after mounting reports done
    /// at once, so it is marked shown instead of staying live until
    /// the appearance window retires it unseen.
    package static func reportsArrivalDone(
        phase: BubbleArrivalPhase, isLiveArrival: Bool
    ) -> Bool {
        phase == .history && isLiveArrival
    }

    /// The reply that may pop now: one that completed in the open
    /// conversation after the baseline was taken. A completion from
    /// before the screen opened this chat, or from another chat the
    /// baseline does not belong to, is history.
    package static func liveReplyID(
        completedReplyID: UUID?, baseline: BubbleArrivalBaseline,
        openConversationID: String?
    ) -> UUID? {
        guard baseline.conversationID == openConversationID,
            let completedReplyID, completedReplyID != baseline.completedReplyID
        else { return nil }
        return completedReplyID
    }
}
