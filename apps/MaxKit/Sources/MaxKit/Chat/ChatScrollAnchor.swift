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
