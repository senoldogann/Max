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

/// Whether the visible bottom of the transcript is at the content's end,
/// within a small slack for padding and rounding. A chat shorter than
/// its viewport is at the bottom by definition.
func chatIsAtBottom(visibleBottom: Double, contentHeight: Double) -> Bool {
    contentHeight - visibleBottom <= 32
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
/// own send always does; what Max adds (a reply, the dots, the card, an
/// approval, a failure) follows only an owner reading at the bottom, so
/// scrolling up to read is never interrupted.
func chatScrollFollowsTail(from old: ChatScrollTail, to new: ChatScrollTail, atBottom: Bool) -> Bool {
    guard new.target != nil else { return false }
    let ownerSent = new.lastOwnerMessageID != nil && new.lastOwnerMessageID != old.lastOwnerMessageID
    return ownerSent || atBottom
}

/// Only the typing dots glide into view as they start. A bubble pops in on
/// its own, and the card, an approval or a failure never animate, so
/// Reduce Motion keeps the transcript still.
func chatScrollAnimatesTail(from old: ChatScrollTail, to new: ChatScrollTail) -> Bool {
    new.target == .typingIndicator && old.target != .typingIndicator
}
