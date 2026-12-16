import SwiftUI

/// The message actions (task 796, `docs/design/chat.md`): reply,
/// copy, and the `ellipsis` menu. A reply's row is reserved under
/// its text and revealed on the Mac by hover or keyboard focus, on
/// the iPhone by a tap; the owner's overlay beside the bubble on
/// the Mac, reserving nothing. The long-press and right-click
/// menus hold the same actions.
public struct MessageHoverActions {
    /// Replies to the message (task 275); nil hides the button.
    public let reply: (() -> Void)?
    /// Copies the message's text; nil for no text, hiding the button.
    public let copy: (() -> Void)?
    /// The rest of the message menu; nil hides the `ellipsis` button.
    public let menu: (() -> AnyView)?

    public init(
        reply: (() -> Void)? = nil, copy: (() -> Void)? = nil,
        menu: (() -> AnyView)? = nil
    ) {
        self.reply = reply
        self.copy = copy
        self.menu = menu
    }
}
