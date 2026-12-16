import SwiftUI

/// One chat message.
///
/// Which side wears a bubble is the owner's message bubble style
/// (task 805): Mine only (the default, task 682's look) bubbles the
/// owner's messages and leaves the assistant's plain; All bubbles
/// both; None leaves both plain, the owner's right-aligned. Rich
/// cards render as their own block under the text in every style.
/// See `docs/design/chat.md`, "Screens and components → Chat".
///
/// A reply longer than one screen shows as two or three parts, one
/// after another (`ReplyBubbleSplitter`), at the paragraph gap so
/// they read as one continuous text. The stored message stays one;
/// the menu and VoiceOver act on the whole. A reply that just
/// completed lands softly with a small pop (`BubbleArrivalModifier`,
/// task 907) and shows part by part, the typing dots standing in for
/// each part still to come; history and Reduce Motion show every
/// part at once, at rest.
public struct MessageBubble: View {

    @Environment(\.accessibilityReduceMotion) var reduceMotion
    /// How many parts a live arrival has shown so far.
    @State private var visibleParts = 1
    /// The arrival decision taken at mount (task 922), seeded from
    /// the eligibility in the inserting state change and never
    /// revised: history stays whole and at rest when eligible
    /// later; live reveals from the first frame. `@State` keeps
    /// the first mount's seed for the row's identity.
    @State private var arrivalPhase: BubbleArrivalPhase
    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) var appearance: AppearanceSettingsStore?
    /// The pointer is over the bubble, or over its hover actions: either
    /// keeps the actions shown, so crossing the gap to a button never
    /// hides it under the pointer.
    @State var bubbleHovered = false
    @State var actionsHovered = false
    /// The iPhone reveal: a tap on a reply shows its action row
    /// (the long-press menu stays as it was); a second tap hides it.
    @State var actionsRevealed = false
    /// Identifiers of action buttons holding keyboard focus, so tabbing
    /// to one reveals the row instead of focusing an invisible button.
    @State var focusedActions: Set<String> = []

    let message: ChatMessage
    /// Where card pictures load from, or nil in previews.
    private let cardImages: CardImageLoader?
    /// Where attachment pictures and files load from, or nil in
    /// previews: attachments then draw their placeholder.
    let attachmentLoader: AttachmentLoader?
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
    let pictureLoader: ChatPictureLoader?
    private let onChooseQuestion: (AskQuestion, QuestionOption) -> Void
    private let canActOnDrafts: Bool
    private let onMessageDraftAction: (MessageDraftCard, MessageDraftAction) async throws -> MessageDraftOut
    private let onPopped: () -> Void
    /// A further part just showed during a live arrival, by index, so the
    /// screen can scroll its top into view.
    private let onPartRevealed: (Int) -> Void
    /// The live-arrival bubble is on screen, so the screen's
    /// appearance window does not retire it unseen (task 907).
    private let onArrivalAppeared: () -> Void
    /// The message actions: the row under a reply's text, or beside
    /// the owner's bubble on the Mac; nil for a message with none.
    let hoverActions: MessageHoverActions?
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
        canActOnDrafts: Bool = false,
        onMessageDraftAction: @escaping (MessageDraftCard, MessageDraftAction) async throws -> MessageDraftOut = { _, _ in
            throw EngineCapabilityMissing(capability: EngineFeature.messageDrafts.rawValue)
        },
        onPopped: @escaping () -> Void = {},
        onPartRevealed: @escaping (Int) -> Void = { _ in },
        onArrivalAppeared: @escaping () -> Void = {},
        hoverActions: MessageHoverActions? = nil,
        onSwipeReply: (() -> Void)? = nil,
        onGoToOriginal: ((UUID) -> Void)? = nil
    ) {
        _arrivalPhase = State(
            initialValue: BubbleArrival.phaseAtMount(isLiveArrival: popsIn))
        self.message = message
        self.cardImages = cardImages
        self.attachmentLoader = attachments
        self.popsIn = popsIn
        self.partBudget = partBudget
        self.numberedQuestionID = numberedQuestionID
        self.pictureLoader = pictureLoader
        self.onChooseQuestion = onChooseQuestion
        self.canActOnDrafts = canActOnDrafts
        self.onMessageDraftAction = onMessageDraftAction
        self.onPopped = onPopped
        self.onPartRevealed = onPartRevealed
        self.onArrivalAppeared = onArrivalAppeared
        self.hoverActions = hoverActions
        self.hasHoverActions = hoverActions != nil
        self.hasHoverReply = hoverActions?.reply != nil
        self.hasHoverCopy = hoverActions?.copy != nil
        self.hasHoverMenu = hoverActions?.menu != nil
        self.onSwipeReply = onSwipeReply
        self.onGoToOriginal = onGoToOriginal
    }

    /// This message's layout from the bubble style, read from the
    /// appearance store like the chat theme, so a change restyles the
    /// open chat at once.
    var layout: MessageBubbleLayout {
        MessageBubbleLayout(
            style: appearance.tokens.messageBubbles, isOwner: message.role.isOwner
        )
    }

    /// Whether the text block draws anything; a card-only reply is its
    /// cards alone, a photo-only message its tiles, no empty bubble.
    var hasTextBlock: Bool {
        !message.text.isEmpty || message.replyQuote != nil || message.location != nil
            || (layout.photoPlacement == .ridesWithText && !message.pictures.isEmpty)
            || !bubbleAttachments.isEmpty
    }

    /// The reply's display parts; the owner's messages never split.
    var parts: [String] {
        message.role.isOwner ? [message.text] : ReplyBubbleSplitter.split(message.text, budget: partBudget)
    }

    /// Parts on screen now: all of them, except during a live arrival,
    /// where each further part waits for its typing dots.
    /// Still arriving: mounted live and not yet retired or marked
    /// shown (task 922). Coming back to a retired row is history.
    private var arrivalIsLive: Bool {
        BubbleArrival.isLive(phase: arrivalPhase, isLiveArrival: popsIn)
    }

    var shownParts: Int {
        BubbleArrival.showsPartsProgressively(
            phase: arrivalPhase, isLiveArrival: popsIn, reduceMotion: reduceMotion)
            ? min(visibleParts, parts.count) : parts.count
    }

    public var body: some View {
        // The column: photo tiles above the text (task 903), text in
        // its lane, cards under it (task 805), then the action row.
        VStack(alignment: .leading, spacing: 10) {
            if hasPhotoTiles { photoTilesLane }
            if hasTextBlock {
                ChatBubbleLane(
                    trailing: message.role.isOwner,
                    fullWidth: layout.textTakesColumnWidth
                ) {
                    textBlock
                        // Beside the owner's bubble, over the column's
                        // empty side; an overlay, so no space is
                        // reserved under the bubble.
                        .overlay(alignment: .topLeading) { ownerActionsView }
                }
                // The iPhone tap reveal sits on the reply itself, not
                // the action row, so tapping an action never hides it.
                .modifier(
                    MessageTapReveal(enabled: hoverActions != nil && !message.role.isOwner) {
                        actionsRevealed.toggle()
                    }
                )
            }
            if shownParts == parts.count, cardsBlock.hasContent { cardsBlock }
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
        .frame(maxWidth: .infinity, alignment: .leading)
        // A plain message has no bubble to catch the pointer, so the
        // whole rectangle stays the hover/swipe/menu area.
        .contentShape(Rectangle())
        .modifier(ReplySwipeGate(enabled: onSwipeReply != nil) { onSwipeReply?() })
        .onHover { bubbleHovered = $0 }
        // The soft arrival pop (task 907), only for a reply that just
        // completed live; the modifier and `BubbleArrival` keep
        // history, scrolling and Reduce Motion at rest.
        .modifier(BubbleArrivalModifier(isLiveArrival: arrivalIsLive))
        .onAppear { if arrivalIsLive { onArrivalAppeared() } }
        .task(id: message.id) { await revealParts() }
        .onChange(of: popsIn) { _, isLive in
            // Mounted as history, eligible only now: the text was
            // already on screen to read, so no pop and no retract —
            // report done at once so the screen marks it shown
            // instead of retiring it unseen (task 922).
            if BubbleArrival.reportsArrivalDone(phase: arrivalPhase, isLiveArrival: isLive) {
                onPopped()
            }
        }
        .onDisappear {
            // Leaving ends the arrival: coming back is history, and
            // history neither pops nor waits on typing dots.
            if arrivalIsLive || popsIn { onPopped() }
        }
        // A card and an option are their own buttons, so a bubble that carries
        // items keeps its children separate; the text parts are their own
        // elements either way, the first carrying the whole spoken message.
        .accessibilityElement(children: .contain)
    }

    /// Shows the parts of a just-completed reply one after another, the
    /// dots standing in for each part still to come, then reports the
    /// arrival done so the screen stops treating it as live. History
    /// and Reduce Motion show everything at once.
    private func revealParts() async {
        guard arrivalIsLive else { return }
        if reduceMotion || parts.count < 2 {
            onPopped()
            return
        }
        while visibleParts < parts.count {
            let next = parts[visibleParts]
            try? await Task.sleep(for: ReplyBubbleSplitter.revealDelay(forPartOfLength: next.count))
            // Retired or superseded mid-reveal: show whole, stop.
            if Task.isCancelled || !arrivalIsLive { return }
            withAnimation(.spring(duration: BubbleArrival.durationSeconds)) {
                visibleParts += 1
            }
            onPartRevealed(visibleParts - 1)
        }
        onPopped()
    }

    /// The text block: the parts in one bubble or plain, as the style
    /// says. A split reply's parts share the one bubble and still read
    /// as one text; a reply's pictures ride in the last part.
    private var textBlock: some View {
        VStack(
            alignment: message.role.isOwner ? .trailing : .leading,
            spacing: message.role.isOwner ? 4 : 10
        ) {
            ForEach(Array(parts.prefix(shownParts).enumerated()), id: \.offset) { index, part in
                partContent(part, index: index)
            }
            if shownParts < parts.count {
                TypingDots(showsLane: false)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Text(localized("Max is typing", table: "Chat")))
            }
        }
        // The lane caps a bubble and the owner's plain text at 88% of
        // the column; plain assistant text takes the whole width.
        .frame(
            maxWidth: layout.textTakesColumnWidth ? .infinity : nil,
            alignment: message.role.isOwner ? .trailing : .leading
        )
        .multilineTextAlignment(message.role.isOwner && !layout.drawsTextBubble ? .trailing : .leading)
        .textSelection(.enabled)
        .padding(.horizontal, layout.bubbleHorizontalPadding)
        .padding(.vertical, layout.bubbleVerticalPadding)
        .background(
            layout.drawsTextBubble ? backgroundColor : Color.clear,
            in: RoundedRectangle(cornerRadius: layout.bubbleRadius, style: .continuous)
        )
    }

    /// The rich cards as their own block under the text (task 805).
    private var cardsBlock: MessageCardsBlock {
        MessageCardsBlock(
            message: message,
            cardImages: cardImages,
            numberedQuestionID: numberedQuestionID,
            canActOnDrafts: canActOnDrafts,
            onChooseQuestion: onChooseQuestion,
            onMessageDraftAction: onMessageDraftAction
        )
    }

    /// One part of the text: the quote above an owner reply, the text,
    /// and in the last part a reply's pictures and the attachments.
    private func partContent(_ part: String, index: Int) -> some View {
        let isLast = index == parts.count - 1
        return VStack(alignment: .leading, spacing: 10) {
            // An owner reply draws its quote above its text (task 642);
            // tapping it scrolls to the original (task 275).
            if index == 0, let quote = message.replyQuote {
                ReplyQuoteView(
                    quote: quote, foreground: foregroundColor,
                    ink: secondaryInk(requested: 0.85, inset: 0.08), images: cardImages,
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
                .foregroundStyle(
                    foregroundColor.opacity(secondaryInk(requested: 0.75).textOpacity)
                )
                .accessibilityIdentifier("chat-message-location")
            }
            if isLast {
                // A reply's pictures ride in the last part; the
                // owner's photos are tiles above the bubble (903).
                if layout.photoPlacement == .ridesWithText, !message.pictures.isEmpty {
                    ChatMessagePictures(pictures: message.pictures, role: message.role, loader: pictureLoader)
                }
                // The other attachments ride in the last part with the
                // cards, the owner's and Max's alike; an attachment-only
                // message is this part with no text above it.
                if !bubbleAttachments.isEmpty {
                    MessageAttachments(
                        attachments: bubbleAttachments, loader: attachmentLoader
                    )
                }
            }
        }
        // VoiceOver reads the parts as one message: the first part
        // carries the whole spoken text. A quote, picture or
        // attachment keeps its own element inside the part; the
        // owner's photo tiles are their own elements above it.
        .accessibilityElement(
            children: (index == 0 && message.replyQuote != nil)
                || (isLast && (message.location != nil || !bubbleAttachments.isEmpty
                    || (layout.photoPlacement == .ridesWithText && !message.pictures.isEmpty)))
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
                // Inside the All bubble (the assistantBubble fill
                // itself) code blocks take `surface` to read apart.
                blockSurface: layout.drawsTextBubble
                    ? MaxTheme.ColorToken.surface.color
                    : MaxTheme.ColorToken.assistantBubble.color
            )
        }
    }

    /// The chat text style: `macChatBody` on the Mac, `body` on iOS.
    private var chatTextStyle: MaxTheme.TextStyle {
        #if os(macOS)
            .macChatBody
        #else
            .body
        #endif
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
            && lhs.canActOnDrafts == rhs.canActOnDrafts
    }
}

/// One display part of a split reply, as a scroll target: the screen
/// scrolls a newly revealed part's top to the top of the visible area.
struct ChatReplyPartID: Hashable {
    let messageID: UUID
    let index: Int
}
