import SwiftUI

/// The Mac hover actions beside a bubble (`docs/mac-design.md`,
/// "Chat"): reply, copy, and the `ellipsis` menu. Built only on the
/// Mac, so iOS bubbles never draw them.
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
