import SwiftUI

/// One chat message.
///
/// Assistant messages are plain text on the background at the column
/// width, no bubble (task 682); the owner's sit on the right in the
/// chat theme's bubble. See `docs/design/chat.md`, "Screens and
/// components → Chat".
///
/// A reply longer than one screen shows as two or three parts, one
/// after another (`ReplyBubbleSplitter`), at the paragraph gap so
/// they read as one continuous text. The stored message stays one;
/// the menu and VoiceOver act on the whole. A reply that just
/// completed pops in part by part, the typing dots standing in for
/// each part still to come; history and Reduce Motion show every
/// part at once.
public struct MessageBubble: View {

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var popped = false
    /// How many parts a live arrival has shown so far.
    @State private var visibleParts = 1
    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    /// The pointer is over the bubble, or over its hover actions: either
    /// keeps the actions shown, so crossing the gap to a button never
    /// hides it under the pointer.
    @State private var bubbleHovered = false
    @State private var actionsHovered = false
    /// The iPhone reveal: a tap on a reply shows its action row
    /// (the long-press menu stays as it was); a second tap hides it.
    @State private var actionsRevealed = false
    /// Identifiers of action buttons holding keyboard focus, so tabbing
    /// to one reveals the row instead of focusing an invisible button.
    @State private var focusedActions: Set<String> = []

    private let message: ChatMessage
    /// Where card pictures load from, or nil in previews.
    private let cardImages: CardImageLoader?
    /// Where attachment pictures and files load from, or nil in
    /// previews: attachments then draw their placeholder.
    private let attachmentLoader: AttachmentLoader?
    private let popsIn: Bool
    /// Characters of reply text that fit one screen of the chat area;
    /// only a reply longer than this splits.
    private let partBudget: Int
    /// The question the Mac number keys can answer, when this reply holds it;
    /// every other question draws no number.
    private let numberedQuestionID: String?
    /// Fetches a picture's bytes, while the engine lists the
    /// `attachments` feature; nil draws placeholders and requests
    /// nothing (task 623).
    private let pictureLoader: ChatPictureLoader?
    private let onChooseQuestion: (AskQuestion, QuestionOption) -> Void
    private let onPopped: () -> Void
    /// A further part just showed during a live arrival, by index, so the
    /// screen can scroll its top into view.
    private let onPartRevealed: (Int) -> Void
    /// The message actions: the row under a reply's text, or beside
    /// the owner's bubble on the Mac; nil for a message with none.
    private let hoverActions: MessageHoverActions?
    /// Which hover buttons show, kept as plain values for `==`: the
    /// closures in `hoverActions` are not Sendable, so the nonisolated
    /// equality may not read them.
    private let hasHoverActions: Bool
    private let hasHoverReply: Bool
    /// Swipe right to reply (task 275), on the bubble itself; nil
    /// where Reply is not offered. Presence only, for `==`.
    private let onSwipeReply: (() -> Void)?
    /// Scrolls to the message this one replies to, on a quote tap.
    private let onGoToOriginal: ((UUID) -> Void)?
    private let hasHoverCopy: Bool
    private let hasHoverMenu: Bool

    public init(
        _ message: ChatMessage,
        cardImages: CardImageLoader? = nil,
        attachments: AttachmentLoader? = nil,
        popsIn: Bool = false,
        partBudget: Int = 600,
        numberedQuestionID: String? = nil,
        pictureLoader: ChatPictureLoader? = nil,
        onChooseQuestion: @escaping (AskQuestion, QuestionOption) -> Void = { _, _ in },
        onPopped: @escaping () -> Void = {},
        onPartRevealed: @escaping (Int) -> Void = { _ in },
        hoverActions: MessageHoverActions? = nil,
        onSwipeReply: (() -> Void)? = nil,
        onGoToOriginal: ((UUID) -> Void)? = nil
    ) {
        self.message = message
        self.cardImages = cardImages
        self.attachmentLoader = attachments
        self.popsIn = popsIn
        self.partBudget = partBudget
        self.numberedQuestionID = numberedQuestionID
        self.pictureLoader = pictureLoader
        self.onChooseQuestion = onChooseQuestion
        self.onPopped = onPopped
        self.onPartRevealed = onPartRevealed
        self.hoverActions = hoverActions
        self.hasHoverActions = hoverActions != nil
        self.hasHoverReply = hoverActions?.reply != nil
        self.hasHoverCopy = hoverActions?.copy != nil
        self.hasHoverMenu = hoverActions?.menu != nil
        self.onSwipeReply = onSwipeReply
        self.onGoToOriginal = onGoToOriginal
    }

    /// Whether the reply draws anything beside its text, and so keeps
    /// separate children for VoiceOver: each item is its own button.
    private var hasItems: Bool {
        !message.cardLists.isEmpty || !message.questions.isEmpty
            || !message.pictures.isEmpty || !message.attachments.isEmpty
            || !message.mailCards.isEmpty
    }

    /// Whether the bubble takes the whole lane width. Cards, mail cards
    /// and questions need it; a picture or an attachment hugs its own.
    private var takesLaneWidth: Bool {
        !message.cardLists.isEmpty || !message.questions.isEmpty || !message.mailCards.isEmpty
    }

    /// The reply's display parts; the owner's messages never split.
    private var parts: [String] {
        message.role.isOwner ? [message.text] : ReplyBubbleSplitter.split(message.text, budget: partBudget)
    }

    /// Parts on screen now: all of them, except during a live arrival,
    /// where each further part waits for its typing dots.
    private var shownParts: Int {
        popsIn && !reduceMotion ? min(visibleParts, parts.count) : parts.count
    }

    public var body: some View {
        ChatBubbleLane(
            trailing: message.role.isOwner,
            fullWidth: takesLaneWidth || !message.role.isOwner
        ) {
            VStack(
                alignment: message.role.isOwner ? .trailing : .leading,
                spacing: message.role.isOwner ? 4 : 10
            ) {
                VStack(
                    alignment: message.role.isOwner ? .trailing : .leading,
                    spacing: message.role.isOwner ? 4 : 10
                ) {
                    ForEach(Array(parts.prefix(shownParts).enumerated()), id: \.offset) { index, part in
                        partBubble(part, index: index)
                    }
                    if shownParts < parts.count {
                        TypingDots(showsLane: false)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text(localized("Max is typing", table: "Chat")))
                    }
                }
                // The iPhone tap reveal sits on the reply itself, not
                // the action row, so tapping an action never hides it.
                .modifier(
                    MessageTapReveal(enabled: hoverActions != nil && !message.role.isOwner) {
                        actionsRevealed.toggle()
                    }
                )
                // The action row sits under a reply's text, left-aligned
                // with it (task 796). It is always in the layout when the
                // reply has actions, only faded, so revealing it never
                // shifts the text or the messages below. The owner's
                // bubble reserves no row: its actions overlay beside it
                // on the Mac, and the phone keeps the long-press menu.
                if !message.role.isOwner {
                    messageActionsView
                }
            }
            // The assistant has no bubble to catch the pointer, so the
            // whole rectangle stays the hover/swipe/menu area.
            .contentShape(Rectangle())
            .modifier(ReplySwipeGate(enabled: onSwipeReply != nil) { onSwipeReply?() })
            // Beside the owner's bubble, over the column's empty side.
            // An overlay, so no space is reserved under the bubble and
            // revealing the actions never shifts the transcript.
            .overlay(alignment: .topLeading) { ownerActionsView }
            .onHover { bubbleHovered = $0 }
        }
        .scaleEffect(popsIn && !popped && !reduceMotion ? 0.85 : 1)
        .opacity(popsIn && !popped ? 0 : 1)
        .onAppear {
            guard popsIn, !popped else { return }
            withAnimation(.spring(duration: 0.35)) { popped = true }
        }
        .task(id: message.id) { await revealParts() }
        .onDisappear {
            // Leaving mid-arrival ends it: coming back is history, and
            // history shows every part at once.
            if popsIn, shownParts < parts.count { onPopped() }
        }
        // A card and an option are their own buttons, so a bubble that carries
        // items keeps its children separate; the text parts are their own
        // elements either way, the first carrying the whole spoken message.
        .accessibilityElement(children: .contain)
    }

    /// Shows the parts of a just-completed reply one after another, the
    /// dots standing in for each part still to come, then reports the
    /// arrival done so the screen stops treating it as live. History
    /// (not `popsIn`) and Reduce Motion show everything at once.
    private func revealParts() async {
        guard popsIn else { return }
        if reduceMotion || parts.count < 2 {
            onPopped()
            return
        }
        while visibleParts < parts.count {
            let next = parts[visibleParts]
            try? await Task.sleep(for: ReplyBubbleSplitter.revealDelay(forPartOfLength: next.count))
            if Task.isCancelled { return }
            withAnimation(.spring(duration: 0.35)) { visibleParts += 1 }
            onPartRevealed(visibleParts - 1)
        }
        onPopped()
    }

    /// One part of the message: the owner's bubble, or the assistant's
    /// plain text. Pictures, cards and questions ride in the last
    /// part; a reply with no text is its pictures alone.
    private func partBubble(_ part: String, index: Int) -> some View {
        let isLast = index == parts.count - 1
        return VStack(alignment: .leading, spacing: 10) {
            // An owner reply draws its quote above its text (task 642);
            // tapping it scrolls to the original (task 275).
            if index == 0, let quote = message.replyQuote {
                ReplyQuoteView(
                    quote: quote, foreground: foregroundColor,
                    onTap: quote.deleted ? nil : quote.targetID.flatMap { id in
                        onGoToOriginal.map { go in { go(id) } }
                    }
                )
            }
            if !part.isEmpty {
                content(part)
            }
            if isLast, let location = message.location {
                // The approximate location this turn carried (task 460):
                // a quiet chip under the owner's words, on both apps.
                HStack(spacing: 4) {
                    MaxIcon.globe.view(size: 12)
                    Text(verbatim: location.chipText)
                        .font(.caption)
                }
                .foregroundStyle(foregroundColor.opacity(0.75))
                .accessibilityIdentifier("chat-message-location")
            }
            if isLast {
                ForEach(Array(message.pictures.enumerated()), id: \.element.id) { position, picture in
                    ChatPictureView(
                        picture: picture,
                        position: position,
                        count: message.pictures.count,
                        loader: pictureLoader
                    )
                }
                // The other attachments ride in the last part with the
                // cards, the owner's and Max's alike; an attachment-only
                // message is this part with no text above it.
                if !attachmentsBesidePictures(message).isEmpty {
                    MessageAttachments(
                        attachments: attachmentsBesidePictures(message), loader: attachmentLoader
                    )
                }
                ForEach(message.cardLists) { list in
                    CardsBlock(list, images: cardImages)
                }
                ForEach(message.mailCards) { MailCardBlock($0) }
                ForEach(message.questions) { question in
                    QuestionBlock(
                        question,
                        showsNumberHints: question.id == numberedQuestionID
                    ) { option in
                        onChooseQuestion(question, option)
                    }
                }
            }
        }
        // The lane caps the owner's bubble at 88% of the column; the
        // assistant's text and a bubble with cards take the whole width.
        .frame(
            maxWidth: takesLaneWidth || !message.role.isOwner ? .infinity : nil,
            alignment: .leading
        )
        .multilineTextAlignment(.leading)
        .textSelection(.enabled)
        .padding(.horizontal, message.role.isOwner ? MaxTheme.Spacing.screenMargin : 0)
        .padding(.vertical, message.role.isOwner ? 12 : 0)
        .background(
            message.role.isOwner ? backgroundColor : Color.clear,
            in: RoundedRectangle(cornerRadius: bubbleRadius, style: .continuous)
        )
        // VoiceOver reads the parts as one message: the first part carries
        // the whole spoken text and the rest say nothing. A quote keeps
        // its own element inside the first part, so it reads as a group
        // before the text and a UI test can find its identifier.
        .accessibilityElement(
            children: (hasItems && isLast) || (index == 0 && message.replyQuote != nil)
                ? .contain : .ignore
        )
        .accessibilityLabel(index == 0 ? spokenText : "")
        .accessibilityIdentifier(
            message.role.isOwner ? "chat-owner-message-\(message.id.uuidString)" : "chat-message-part"
        )
        .id(ChatReplyPartID(messageID: message.id, index: index))
    }

    /// Assistant replies render Markdown blocks: lists, tasks, quotes,
    /// tables, code, rules and headings, every heading at `rowTitle` so a
    /// reply never outgrows its text. The owner's stay a single run of
    /// inline text.
    @ViewBuilder
    private func content(_ part: String) -> some View {
        if message.role.isOwner {
            MarkdownBlocksView(
                content: part,
                lists: false,
                textStyle: chatTextStyle,
                foreground: foregroundColor,
                codeForeground: nil,
                linkColor: linkColor
            )
        } else {
            MarkdownBlocksView(
                content: part,
                headingScale: .bubble,
                textStyle: chatTextStyle,
                foreground: foregroundColor,
                // The code face marks inline code; textSecondary would miss
                // 4.5:1 on the background.
                codeForeground: nil,
                linkColor: linkColor,
                blockSurface: MaxTheme.ColorToken.assistantBubble.color
            )
        }
    }

    /// The Mac bubble radius is its own token; iOS keeps the shared one
    /// (`docs/mac-design.md`, "Tokens"). The padding is the shared
    /// 16 horizontal / 12 vertical on both.
    private var bubbleRadius: CGFloat {
        #if os(macOS)
            MaxTheme.Radius.bubbleMac
        #else
            MaxTheme.Radius.bubble
        #endif
    }

    /// The chat text style: `macChatBody` on the Mac, `body` on iOS.
    private var chatTextStyle: MaxTheme.TextStyle {
        #if os(macOS)
            .macChatBody
        #else
            .body
        #endif
    }

    /// The plain icon actions (task 796): reply, copy, and the
    /// `ellipsis` menu, no background plate, in the row under a reply
    /// or beside the owner's bubble. On the Mac they show while the
    /// pointer is over the message or the row, or while one holds
    /// keyboard focus; on the iPhone a tap on the reply reveals them.
    /// They stay in the accessibility tree while faded out, so
    /// VoiceOver reaches the same actions the menu holds.
    @ViewBuilder
    private var messageActionsView: some View {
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
    private var ownerActionsView: some View {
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

    /// The owner's bubble color; the assistant has no bubble.
    private var backgroundColor: Color {
        Color(pair: appearance.tokens.userBubble)
    }

    private var foregroundColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.onUserBubble)
            : MaxTheme.TextStyle.body.colorToken.color
    }

    /// Links take the chat theme's accent, except on the owner's bubble,
    /// where the bubble's own text color is the readable one.
    private var linkColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.onUserBubble)
            : Color(pair: appearance.tokens.accent)
    }

    /// VoiceOver says who spoke before it reads the text. A reply is read
    /// without its Markdown marks, and a table row by row with each cell's
    /// column, from the same cache as the rendering.
    private var spokenText: String {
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

extension MessageBubble: Equatable {
    /// Bubbles compare by what they draw, so a transcript change elsewhere
    /// skips this body. The callbacks are left out: the screen builds new
    /// closures on every body, and what they do depends only on the
    /// message's id. The picture loader counts by its presence only:
    /// its arrival after the version check must redraw a placeholder
    /// into a loading picture, a new closure for the same engine
    /// must not. Which hover buttons show is drawn, though: the
    /// `ellipsis` comes and goes with the session (an owner message can
    /// be revised only once its run ends), not with the message.
    public nonisolated static func == (lhs: MessageBubble, rhs: MessageBubble) -> Bool {
        lhs.message == rhs.message && lhs.cardImages === rhs.cardImages
            && lhs.attachmentLoader === rhs.attachmentLoader
            && lhs.popsIn == rhs.popsIn
            && lhs.partBudget == rhs.partBudget
            && lhs.numberedQuestionID == rhs.numberedQuestionID
            && (lhs.pictureLoader == nil) == (rhs.pictureLoader == nil)
            && lhs.hasHoverActions == rhs.hasHoverActions
            && lhs.hasHoverReply == rhs.hasHoverReply
            && lhs.hasHoverCopy == rhs.hasHoverCopy
            && lhs.hasHoverMenu == rhs.hasHoverMenu
            && (lhs.onSwipeReply == nil) == (rhs.onSwipeReply == nil)
    }
}

/// One display part of a split reply, as a scroll target: the screen
/// scrolls a newly revealed part's top to the top of the visible area.
struct ChatReplyPartID: Hashable {
    let messageID: UUID
    let index: Int
}
