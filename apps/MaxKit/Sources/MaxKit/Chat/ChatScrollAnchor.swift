import Foundation

/// Where the transcript holds its place when its content changes size: at
/// the bottom when the owner was already there, at the top when they had
/// scrolled up. Only the size-change anchor follows this. The scroll
/// position's identity always reads the topmost visible row: an anchor that
/// flips with where the owner reads makes SwiftUI realign the remembered
/// row to the new anchor, which fights every scroll to the end.
enum ChatScrollSizeChangeAnchor: Equatable {
    case top
    case bottom
}

/// The anchor for a size change, from where the owner was reading.
func chatScrollSizeChangeAnchor(atBottom: Bool) -> ChatScrollSizeChangeAnchor {
    atBottom ? .bottom : .top
}

/// The transcript's scroll geometry, as SwiftUI's `ScrollGeometry` reports it.
struct ChatScrollMetrics: Equatable {
    /// The scroll offset: minus the top inset while the scroll view rests
    /// at the top.
    var contentOffsetY: Double
    /// The viewport inside the content insets, not the frame: the top
    /// chrome, the composer bar and, on iOS, the keyboard are already taken
    /// out of it, so the bottom inset is never subtracted again.
    var containerHeight: Double
    var contentHeight: Double
    /// The top chrome the transcript scrolls under, between the frame's top
    /// edge and the viewport's.
    var topInset: Double
    /// The composer bar and, on iOS, the keyboard under the viewport.
    var bottomInset: Double

    /// The scroll view's whole height, chrome and keyboard included: one
    /// screen, whether the keyboard is up or down.
    var screenHeight: Double { topInset + containerHeight + bottomInset }
}

/// How far from the content's end still counts as reading at the end: room
/// for padding and rounding.
let chatScrollEndSlack = 32.0

/// Whether the owner sees the content's end above the composer (and the
/// keyboard), within a small slack for padding and rounding. A chat shorter
/// than its viewport is at the bottom by definition.
func chatIsAtBottom(_ metrics: ChatScrollMetrics) -> Bool {
    chatScrollDistanceFromEnd(metrics) <= chatScrollEndSlack
}

/// Whether one geometry change resized the viewport: the keyboard rising
/// or falling, or the composer growing with a second line.
func chatScrollViewportResized(from old: ChatScrollMetrics, to new: ChatScrollMetrics) -> Bool {
    abs(new.containerHeight - old.containerHeight) >= 0.5
}

/// What the scroll view is doing, from SwiftUI's scroll phase: resting,
/// following the owner's finger, wheel or fling, or animating a scroll.
enum ChatScrollMotion: Equatable {
    case idle
    case owner
    case animating
}

/// Who moves the offset during one geometry change.
enum ChatScrollDriver: Equatable {
    /// The owner: a drag, a fling, a wheel, or a system scroll such as a
    /// tap on the status bar.
    case owner
    /// The transcript's own animated scroll to its end: the jump circle,
    /// or the typing dots gliding in.
    case scrollingToEnd
    /// Nothing scrolls: only layout (rows measuring, the viewport resizing,
    /// a scroll view clamping its offset) moves the offset.
    case atRest
}

func chatScrollDriver(_ motion: ChatScrollMotion, scrollingToEnd: Bool) -> ChatScrollDriver {
    if motion == .owner { return .owner }
    if scrollingToEnd { return .scrollingToEnd }
    return motion == .animating ? .owner : .atRest
}

/// Whether an offset moved at rest can be the owner. On iOS every owner
/// scroll passes through the interacting or decelerating phase, so a
/// resting scroll view moves only with layout. A Mac mouse wheel may scroll
/// without a phase, so there a resting move is the owner's unless the
/// viewport or the content changed size with it.
#if os(macOS)
let chatScrollRestingMovesMayBeOwner = true
#else
let chatScrollRestingMovesMayBeOwner = false
#endif

/// Whether the owner moved the offset in one geometry change. The
/// transcript's own scroll to its end never counts, and neither does
/// layout: content that shrinks or grows under the offset (a reconnect
/// reloading the chat, lazy rows taking their real heights) and the
/// keyboard or the composer resizing the viewport.
func chatOwnerScrolled(
    from old: ChatScrollMetrics, to new: ChatScrollMetrics, driver: ChatScrollDriver,
    restingMovesMayBeOwner: Bool
) -> Bool {
    guard abs(new.contentOffsetY - old.contentOffsetY) >= 0.5 else { return false }
    switch driver {
    case .owner: return true
    case .scrollingToEnd: return false
    case .atRest:
        let contentResized = abs(new.contentHeight - old.contentHeight) >= 0.5
        return restingMovesMayBeOwner && !contentResized && !chatScrollViewportResized(from: old, to: new)
    }
}

/// Whether the owner reads at the bottom after one geometry change. Only
/// the owner scrolling says where they read now; anything else keeps the
/// answer from before, so an owner at the bottom is still followed when a
/// bubble pops in, the keyboard rises or the chat reloads. Without a
/// scroll, an end that comes into view also counts. A drag that began at
/// the end keeps it until the content moved further than the keyboard's
/// fall made room for (`chatDragKeepsEnd`), measured from where the drag
/// began, so frames where the offset moves before the inset changes never
/// decide it.
func chatReadsAtBottom(
    from old: ChatScrollMetrics, to new: ChatScrollMetrics, wasAtBottom: Bool, driver: ChatScrollDriver,
    drag: ChatScrollDrag?, restingMovesMayBeOwner: Bool
) -> Bool {
    if driver == .owner, let drag, chatDragKeepsEnd(drag, to: new) {
        return true
    }
    let ownerScrolled = chatOwnerScrolled(
        from: old, to: new, driver: driver, restingMovesMayBeOwner: restingMovesMayBeOwner
    )
    return ownerScrolled ? chatIsAtBottom(new) : wasAtBottom || chatIsAtBottom(new)
}

/// Whether the transcript scrolls its end back into view after one
/// geometry change: the owner reads at the bottom and the end is no longer
/// above the composer. The one rule for the keyboard rising, the composer
/// growing, and rows taking their real heights. Only at rest: never under
/// the owner's finger, and never while the transcript animates to its end
/// itself, where a second scroll would cut the glide short. Both are
/// checked again once the scroll comes to rest (`chatScrollSettlesAtEnd`).
/// An offset that layout left past the content's end comes back too,
/// wherever the owner read: the viewport shows no row and no jump circle,
/// and no scroll phase follows to bring it back (task 881).
func chatScrollKeepsEndInView(
    from old: ChatScrollMetrics, to new: ChatScrollMetrics, wasAtBottom: Bool, driver: ChatScrollDriver,
    restingMovesMayBeOwner: Bool
) -> Bool {
    guard driver == .atRest else { return false }
    if chatScrollRestsPastEnd(new) { return true }
    let reads = chatReadsAtBottom(
        from: old, to: new, wasAtBottom: wasAtBottom, driver: driver, drag: nil,
        restingMovesMayBeOwner: restingMovesMayBeOwner
    )
    return reads && !chatIsAtBottom(new)
}

/// Whether the transcript scrolls to its end as a scroll comes to rest: an
/// owner reading at the bottom whose end is not in view (a jump that lazy
/// rows measuring on the way left short), or an offset resting past the
/// content's end, which shows an empty transcript.
func chatScrollSettlesAtEnd(_ metrics: ChatScrollMetrics, atBottom: Bool) -> Bool {
    (atBottom && !chatIsAtBottom(metrics)) || chatScrollRestsPastEnd(metrics)
}

/// Whether the viewport's bottom sits below the content's end, beyond the
/// slack: possible only when the content shrank under a resting offset.
func chatScrollRestsPastEnd(_ metrics: ChatScrollMetrics) -> Bool {
    let visibleBottom = metrics.contentOffsetY + metrics.topInset + metrics.containerHeight
    return metrics.contentHeight > metrics.containerHeight && visibleBottom - metrics.contentHeight > chatScrollEndSlack
}

/// How far the content's end sits below the viewport's bottom edge; zero
/// when the end is in view.
func chatScrollDistanceFromEnd(_ metrics: ChatScrollMetrics) -> Double {
    let visibleBottom = metrics.contentOffsetY + metrics.topInset + metrics.containerHeight
    return max(0, metrics.contentHeight - visibleBottom)
}

/// How far below one screen the end must come back before a shown circle
/// hides again, as a share of the screen.
let chatJumpToEndHideShare = 0.75

/// Whether the jump-to-latest circle shows: once the end is more than one
/// screen away, and a shown circle stays until the end is back within
/// three quarters of a screen. The gap keeps the circle from flipping on
/// every frame while lazy rows measure at the edge, which re-ran the
/// transcript in a loop and froze the app. A screen is the scroll view's
/// whole height, not the viewport, so the keyboard or a taller composer
/// never lowers the bar.
func chatShowsJumpToEnd(_ metrics: ChatScrollMetrics, isShowing: Bool) -> Bool {
    guard metrics.containerHeight > 0 else { return false }
    let distance = chatScrollDistanceFromEnd(metrics)
    let bar = isShowing ? metrics.screenHeight * chatJumpToEndHideShare : metrics.screenHeight
    return distance > bar
}

/// What the bottom of the transcript is made of. A change to it may scroll
/// the transcript to `target`; a reply token still being collected changes
/// none of it.
struct ChatScrollTail: Equatable {
    /// The last visible item, where every scroll to the bottom aims.
    var target: ChatTimelineRow.ID?
    /// The last message or approval row, such as a bubble popping in above the card.
    var lastRow: ChatTimelineRow.ID?
    /// The newest approval card, which can sit above a message waiting in line.
    var lastApprovalID: String?
    /// The owner's newest message, so their own send always scrolls.
    var lastOwnerMessageID: UUID?
}

func chatScrollTail(_ transcript: ChatTranscript) -> ChatScrollTail {
    ChatScrollTail(
        target: chatScrollTarget(transcript),
        lastRow: chatTimelineRows(transcript).last?.id,
        lastApprovalID: transcript.approvals.last?.id,
        lastOwnerMessageID: transcript.messages.last {
            $0.role.isOwner && !$0.isScheduledEvent
        }?.id
    )
}

/// Whether a change at the bottom scrolls to the new target. The owner's
/// own send and a new approval always do: an approval holds the run until
/// the owner answers it. The rest of what Max adds (a reply, the dots, the
/// card, a failure) follows only an owner reading at the bottom, and never
/// under their finger: a reply that lands mid-drag is brought into view as
/// the scroll rests (`chatScrollPhaseStep`), so scrolling up to read is
/// interrupted only for a decision.
func chatScrollFollowsTail(
    from old: ChatScrollTail, to new: ChatScrollTail, atBottom: Bool, ownerScrolling: Bool
) -> Bool {
    guard new.target != nil else { return false }
    let ownerSent = new.lastOwnerMessageID != nil && new.lastOwnerMessageID != old.lastOwnerMessageID
    // A new approval blocks the run until the owner answers it, so it is
    // brought into view wherever the owner reads, like their own send.
    let approvalArrived = new.lastApprovalID != nil && new.lastApprovalID != old.lastApprovalID
    return ownerSent || approvalArrived || (atBottom && !ownerScrolling)
}

/// Only the typing dots glide into view as they start. A bubble pops in on
/// its own, and the card, an approval or a failure never animate, so
/// Reduce Motion keeps the transcript still.
func chatScrollAnimatesTail(from old: ChatScrollTail, to new: ChatScrollTail) -> Bool {
    new.target == .typingIndicator && old.target != .typingIndicator
}
