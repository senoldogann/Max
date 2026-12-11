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
    let visibleBottom = metrics.contentOffsetY + metrics.topInset + metrics.containerHeight
    return metrics.contentHeight - visibleBottom <= 32
}

/// Whether the owner reads at the bottom after one geometry change. Only a
/// moved offset (the owner scrolling, or a scroll landing) says where they
/// read now. Content that grows under a still offset, such as a bubble
/// popping in, the live card taking its frame's height or the keyboard
/// rising, keeps the answer from before it grew: the geometry reports the
/// growth before the transcript's change can scroll to it, and an owner at
/// the bottom must still be followed.
func chatReadsAtBottom(from old: ChatScrollMetrics, to new: ChatScrollMetrics, wasAtBottom: Bool) -> Bool {
    abs(new.contentOffsetY - old.contentOffsetY) < 0.5 ? wasAtBottom : chatIsAtBottom(new)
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
