import SwiftUI

/// The message actions in the row under a bubble (task 796,
/// `docs/design/chat.md`): reply, copy, and the `ellipsis` menu. The
/// Mac reveals the row on hover or keyboard focus, the iPhone on a
/// tap; the long-press and right-click menus hold the same actions.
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
