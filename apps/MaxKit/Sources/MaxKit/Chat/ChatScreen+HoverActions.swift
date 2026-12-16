import SwiftUI

/// The message actions under a bubble, split out of `ChatScreen.swift`
/// for the 400-line rule.
extension ChatScreen {
    /// The message actions (task 796): reply, copy, and the `ellipsis`
    /// menu with the message menu's items. The Mac reveals them on
    /// hover, the iPhone on a tap; the row and its placement are shared.
    func hoverActions(for message: ChatMessage) -> MessageHoverActions? {
        let canReply = session.canReply(to: message)
        let hasMenu = session.canRevise(message) || offersReplyActions(message)
            || message.replyQuote?.targetID != nil
        guard canReply || !message.text.isEmpty || hasMenu else { return nil }
        return MessageHoverActions(
            reply: canReply ? { session.beginReply(to: message) } : nil,
            copy: message.text.isEmpty
                ? nil
                : {
                    copyToClipboard(
                        message.role.isOwner
                            ? message.text
                            : MarkdownRenderCache.spokenText(for: message.text)
                    )
                },
            menu: hasMenu ? { AnyView(messageMenu(message)) } : nil
        )
    }
}
