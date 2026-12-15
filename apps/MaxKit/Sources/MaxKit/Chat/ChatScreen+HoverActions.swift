import SwiftUI

/// The Mac hover actions beside a bubble, split out of `ChatScreen.swift`
/// for the 400-line rule.
extension ChatScreen {
    /// The Mac hover actions beside a bubble: copy, and the `ellipsis`
    /// menu with the same items the right-click menu holds, so the two
    /// never drift. Reply is absent until replying exists. Nil on iOS,
    /// and for a message with no text to copy.
    func hoverActions(for message: ChatMessage) -> MessageHoverActions? {
        #if os(macOS)
            guard !message.text.isEmpty || session.canReply(to: message) else { return nil }
            let hasMenu = session.canRevise(message) || offersReplyActions(message)
            return MessageHoverActions(
                copy: {
                    copyToClipboard(
                        message.role.isOwner
                            ? message.text
                            : MarkdownRenderCache.spokenText(for: message.text)
                    )
                },
                menu: hasMenu ? { AnyView(messageMenu(message)) } : nil,
                reply: session.canReply(to: message)
                    ? { session.beginReply(to: message) } : nil
            )
        #else
            return nil
        #endif
    }
}
