import SwiftUI

/// The message actions beside or under a bubble, split out of
/// `ChatScreen.swift` for the 400-line rule.
extension ChatScreen {
    /// The message actions (task 796): reply, copy, and the `ellipsis`
    /// menu with the message menu's items. A reply's row sits under
    /// its text, revealed on the Mac by hover and on the iPhone by a
    /// tap; the owner's sit beside the bubble on the Mac only, so no
    /// row is reserved under it, and the iPhone owner's actions stay
    /// in the long-press menu and the swipe.
    func hoverActions(for message: ChatMessage) -> MessageHoverActions? {
        #if os(iOS)
            guard !message.role.isOwner else { return nil }
        #endif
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
