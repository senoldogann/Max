import SwiftUI

/// The Mac hover actions beside a bubble (`docs/mac-design.md`, "Chat"):
/// copy, and the `ellipsis` menu holding the rest of what the right-click
/// menu holds. Reply joins them once replying exists; until then it is
/// absent, not dead. The screen builds these only on the Mac, so iOS
/// bubbles never draw them.
public struct MessageHoverActions {
    /// Copies the message's text, as the menu's "Copy text" does.
    public let copy: () -> Void
    /// The rest of the message menu, or nil when the message has none
    /// beyond copying, which hides the `ellipsis` button.
    public let menu: (() -> AnyView)?
    /// Replies to the message (task 275), or nil when the engine
    /// cannot take a reply target, which hides the button.
    public let reply: (() -> Void)?

    public init(
        copy: @escaping () -> Void, menu: (() -> AnyView)? = nil,
        reply: (() -> Void)? = nil
    ) {
        self.copy = copy
        self.menu = menu
        self.reply = reply
    }
}
