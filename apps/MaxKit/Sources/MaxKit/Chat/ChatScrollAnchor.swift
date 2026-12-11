import Foundation

/// Where the transcript holds its place when its size changes: at the
/// bottom when the owner was already there, at the topmost visible row
/// when they had scrolled up. The row itself is held by the scroll
/// position's identity, so a re-layout (an appearance change recolors
/// every bubble) keeps the same message in view instead of landing
/// wherever the lazy stack's estimated heights put the old offset.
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
}

/// Whether the owner sees the content's end above the composer (and the
/// keyboard), within a small slack for padding and rounding. A chat shorter
/// than its viewport is at the bottom by definition.
func chatIsAtBottom(_ metrics: ChatScrollMetrics) -> Bool {
    chatScrollDistanceFromEnd(metrics) <= 32
}

/// Whether one geometry change resized the viewport: the keyboard rising
/// or falling, or the composer growing with a second line. These change
/// only the scroll view's safe-area insets, so its frame and its content
/// keep their sizes and SwiftUI's size-change anchor never applies: the
/// offset stays where it was and the content's end slips under the
/// composer unless the transcript scrolls it back.
func chatScrollViewportResized(from old: ChatScrollMetrics, to new: ChatScrollMetrics) -> Bool {
    abs(new.containerHeight - old.containerHeight) >= 0.5
}

/// Whether the owner reads at the bottom after one geometry change. Only
/// the owner scrolling (or a scroll landing) moves the offset under an
/// unchanged viewport, so only that says where they read now. Content that
/// grows under a still offset, such as a bubble popping in or the live card
/// taking its frame's height, keeps the answer from before it grew: the
/// geometry reports the growth before the transcript's change can scroll to
/// it, and an owner at the bottom must still be followed. A resized viewport
/// keeps it too, even when the scroll view clamps its offset to the new
/// bounds as the keyboard falls. Without a scroll, an end that comes into
/// view (the viewport growing, rows getting shorter) also counts.
func chatReadsAtBottom(from old: ChatScrollMetrics, to new: ChatScrollMetrics, wasAtBottom: Bool) -> Bool {
    let offsetMoved = abs(new.contentOffsetY - old.contentOffsetY) >= 0.5
    let ownerScrolled = offsetMoved && !chatScrollViewportResized(from: old, to: new)
    return ownerScrolled ? chatIsAtBottom(new) : wasAtBottom || chatIsAtBottom(new)
}

/// Whether the transcript scrolls its end back into view after one
/// geometry change: the owner read at the bottom, did not scroll away, and
/// the end is no longer above the composer. The one rule for the keyboard
/// rising, the composer growing, and rows taking their real heights after
/// a chat opens (lazy rows, cards and the live card measure late).
func chatScrollKeepsEndInView(from old: ChatScrollMetrics, to new: ChatScrollMetrics, wasAtBottom: Bool) -> Bool {
    chatReadsAtBottom(from: old, to: new, wasAtBottom: wasAtBottom) && !chatIsAtBottom(new)
}

/// How far the content's end sits below the viewport's bottom edge; zero
/// when the end is in view.
func chatScrollDistanceFromEnd(_ metrics: ChatScrollMetrics) -> Double {
    let visibleBottom = metrics.contentOffsetY + metrics.topInset + metrics.containerHeight
    return max(0, metrics.contentHeight - visibleBottom)
}

/// Whether the jump-to-latest circle shows: only once the owner reads more
/// than one viewport above the end, so a small scroll never brings it up.
func chatShowsJumpToEnd(_ metrics: ChatScrollMetrics) -> Bool {
    metrics.containerHeight > 0 && chatScrollDistanceFromEnd(metrics) > metrics.containerHeight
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
        lastOwnerMessageID: transcript.messages.last { $0.role.isOwner }?.id
    )
}

/// Whether a change at the bottom scrolls to the new target. The owner's
/// own send and a new approval always do: an approval holds the run until
/// the owner answers it. The rest of what Max adds (a reply, the dots, the
/// card, a failure) follows only an owner reading at the bottom, so
/// scrolling up to read is interrupted only for a decision.
func chatScrollFollowsTail(from old: ChatScrollTail, to new: ChatScrollTail, atBottom: Bool) -> Bool {
    guard new.target != nil else { return false }
    let ownerSent = new.lastOwnerMessageID != nil && new.lastOwnerMessageID != old.lastOwnerMessageID
    // A new approval blocks the run until the owner answers it, so it is
    // brought into view wherever the owner reads, like their own send.
    let approvalArrived = new.lastApprovalID != nil && new.lastApprovalID != old.lastApprovalID
    return ownerSent || approvalArrived || atBottom
}

/// Only the typing dots glide into view as they start. A bubble pops in on
/// its own, and the card, an approval or a failure never animate, so
/// Reduce Motion keeps the transcript still.
func chatScrollAnimatesTail(from old: ChatScrollTail, to new: ChatScrollTail) -> Bool {
    new.target == .typingIndicator && old.target != .typingIndicator
}
