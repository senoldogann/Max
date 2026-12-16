import SwiftUI

/// The message actions, bubble colors and spoken text, split out of
/// `MessageBubble.swift` for the 400-line rule. The members the
/// bubble's body and parts read are internal, not private, because
/// they read them from that file.
extension MessageBubble {
    /// The plain icon actions (task 796): reply, copy, and the
    /// `ellipsis` menu, no background plate, in the row under a reply
    /// or beside the owner's bubble. On the Mac they show while the
    /// pointer is over the message or the row, or while one holds
    /// keyboard focus; on the iPhone a tap on the reply reveals them.
    /// They stay in the accessibility tree while faded out, so
    /// VoiceOver reaches the same actions the menu holds.
    @ViewBuilder
    var messageActionsView: some View {
        if let hoverActions {
            let shown = shownParts == parts.count
                && (bubbleHovered || actionsHovered || actionsRevealed
                    || !focusedActions.isEmpty)
            HStack(spacing: 4) {
                if let reply = hoverActions.reply {
                    MessageHoverButton(
                        icon: .reply, label: localized("Reply", table: "Push"),
                        identifier: "chat-message-hover-reply", action: reply,
                        onFocusChange: { focusChanged("chat-message-hover-reply", $0) }
                    )
                }
                if let copy = hoverActions.copy {
                    MessageHoverButton(
                        icon: .copy, label: localized("Copy text", table: "Chat"),
                        identifier: "chat-message-hover-copy", action: copy,
                        onFocusChange: { focusChanged("chat-message-hover-copy", $0) }
                    )
                }
                if let menu = hoverActions.menu {
                    Menu {
                        menu()
                    } label: {
                        MessageHoverButtonLabel(icon: .more) {
                            focusChanged("chat-message-hover-menu", $0)
                        }
                    }
                    .menuStyle(.button)
                    .buttonStyle(MaxIconButtonStyle.quiet)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .accessibilityLabel(Text(localized("Message actions", table: "Chat")))
                    .accessibilityIdentifier("chat-message-hover-menu")
                }
            }
            .opacity(shown ? 1 : 0)
            .allowsHitTesting(shown)
            .animation(
                reduceMotion ? nil : .easeOut(duration: 0.15), value: shown
            )
            .onHover { actionsHovered = $0 }
        }
    }

    /// The owner's actions beside the bubble, as before task 796: the
    /// same row, overlaid on the column's empty side instead of
    /// reserving a row under the bubble. The padding on the bubble's
    /// side bridges the gap, so the pointer stays inside this frame
    /// on its way to a button.
    @ViewBuilder
    var ownerActionsView: some View {
        if message.role.isOwner, let hoverActions {
            messageActionsView
                .padding(.trailing, 4)
                .offset(x: -ownerActionsWidth(hoverActions))
        }
    }

    /// How far the owner's actions sit from the bubble's edge: their
    /// own width (one target per button, 4 pt apart, 4 pt of bridging
    /// padding), outward from the bubble.
    private func ownerActionsWidth(_ actions: MessageHoverActions) -> CGFloat {
        let buttons = (actions.reply == nil ? 0 : 1) + (actions.copy == nil ? 0 : 1)
            + (actions.menu == nil ? 0 : 1)
        #if os(iOS)
            let target = MaxTheme.Spacing.minTouchTarget
        #else
            let target: CGFloat = 28
        #endif
        return CGFloat(buttons) * target + CGFloat(max(buttons - 1, 0)) * 4 + 4
    }

    private func focusChanged(_ identifier: String, _ focused: Bool) {
        if focused {
            focusedActions.insert(identifier)
        } else {
            focusedActions.remove(identifier)
        }
    }

    /// The bubble's fill: the theme's, or `assistantBubble` (All).
    var backgroundColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.userBubble)
            : MaxTheme.ColorToken.assistantBubble.color
    }

    /// The owner's bubble text color on it; plain text is `textPrimary`.
    var foregroundColor: Color {
        message.role.isOwner && layout.drawsTextBubble
            ? Color(pair: appearance.tokens.onUserBubble)
            : MaxTheme.ColorToken.textPrimary.color
    }

    /// How secondary text (quote, location chip) is dimmed here: a preset
    /// keeps the requested dimming; a custom bubble keeps 4.5:1 (task 920).
    func secondaryInk(requested: Double, inset: Double = 0) -> MaxContrast.SecondaryInk {
        guard message.role.isOwner, layout.drawsTextBubble,
            let custom = appearance.tokens.customBubbleColor
        else { return MaxContrast.SecondaryInk(textOpacity: requested, insetOpacity: inset) }
        return MaxContrast.secondaryInk(
            textHex: appearance.tokens.onUserBubble.light, bubbleHex: custom,
            requestedOpacity: requested, insetOpacity: inset
        )
    }

    /// Links take the chat theme's accent, except on the owner's bubble,
    /// where the bubble's own text color is the readable one.
    var linkColor: Color {
        message.role.isOwner && layout.drawsTextBubble
            ? Color(pair: appearance.tokens.onUserBubble)
            : Color(pair: appearance.tokens.accent)
    }

    /// VoiceOver says who spoke before it reads the text. A reply is read
    /// without its Markdown marks, and a table row by row with each cell's
    /// column, from the same cache as the rendering.
    var spokenText: String {
        if message.text.isEmpty {
            return ""
        }
        let spoken: String
        if message.role.isOwner, let quote = message.replyQuote {
            spoken = String(
                localized: "You, replying to \(replyQuoteSpokenTitle(quote)): \(message.text)", table: "Chat", bundle: .module
            )
        } else {
            spoken = message.role.isOwner
                ? String(localized: "You: \(message.text)", table: "Chat", bundle: .module)
                : MarkdownRenderCache.spokenText(for: message.text)
        }
        guard let location = message.location else { return spoken }
        let chip = String(localized: "Approximate location", bundle: .module)
        return "\(spoken). \(chip): \(location.chipText)"
    }
}
