import SwiftUI

/// The Mac hover actions beside a bubble, split out of `ChatScreen.swift`
/// for the 400-line rule.
extension ChatScreen {
    /// The Mac hover actions: reply, copy, and the `ellipsis` menu
    /// with the right-click menu's items. Nil on iOS.
    func hoverActions(for message: ChatMessage) -> MessageHoverActions? {
        #if os(macOS)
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
        #else
            return nil
        #endif
    }
}
