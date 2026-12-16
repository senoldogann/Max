import SwiftUI

/// Where a reply's rich cards draw relative to its text (task 805):
/// their own block under it, as wide as the column, never beside the
/// text or inside the text bubble.
enum MessageCardsPlacement: Equatable {
    case ownBlockUnderText
}

/// Where a message's photos draw relative to its text (task 903):
/// the owner's sent photos are their own tiles above the bubble,
/// like Messages; a picture in Max's reply rides with the text.
enum MessagePhotoPlacement: Equatable {
    case ownTilesAboveText
    case ridesWithText
}

/// The layout one message bubble makes from the owner's bubble style
/// (task 805), as plain values the tests pin without drawing.
struct MessageBubbleLayout: Equatable {
    let style: MessageBubbleStyle
    let isOwner: Bool

    var drawsTextBubble: Bool { style.drawsBubble(isOwner: isOwner) }

    /// Plain assistant text takes the column; a bubble and the owner's
    /// plain text keep the lane's 88% cap.
    var textTakesColumnWidth: Bool { !isOwner && !drawsTextBubble }

    /// Rich cards are their own block under the text in every style.
    var cardsPlacement: MessageCardsPlacement { .ownBlockUnderText }

    /// The owner's sent photos are tiles above the bubble in every
    /// style (task 903); a reply's pictures ride with its text.
    var photoPlacement: MessagePhotoPlacement {
        isOwner ? .ownTilesAboveText : .ridesWithText
    }

    /// Corner radius: the owner's token, the assistant's 20 (All).
    var bubbleRadius: CGFloat {
        if !isOwner {
            return 20
        }
        #if os(macOS)
            return MaxTheme.Radius.bubbleMac
        #else
            return MaxTheme.Radius.bubble
        #endif
    }

    /// Horizontal bubble padding: owner 16, assistant (All) 14, plain 0.
    var bubbleHorizontalPadding: CGFloat {
        guard drawsTextBubble else { return 0 }
        return isOwner ? MaxTheme.Spacing.screenMargin : 14
    }

    /// Vertical bubble padding: owner 12, assistant (All) 10, plain 0.
    var bubbleVerticalPadding: CGFloat {
        guard drawsTextBubble else { return 0 }
        return isOwner ? 12 : 10
    }
}

/// A reply's rich cards as their own block under its text (task 805):
/// card lists, mail cards and questions, as wide as the column. The
/// iPhone strip and the Mac row with hover, pointer and arrow-key
/// paging are `CardsBlock` itself; this only gives cards their place.
struct MessageCardsBlock: View {
    let message: ChatMessage
    let cardImages: CardImageLoader?
    let numberedQuestionID: String?
    let canActOnDrafts: Bool
    let onChooseQuestion: (AskQuestion, QuestionOption) -> Void
    let onMessageDraftAction: (MessageDraftCard, MessageDraftAction) async throws -> MessageDraftOut

    var hasContent: Bool {
        !message.cardLists.isEmpty || !message.mailCards.isEmpty || !message.questions.isEmpty
            || !message.officeFileCards.isEmpty || !message.messageDraftCards.isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(message.cardLists) { CardsBlock($0, images: cardImages) }
            ForEach(message.mailCards) { MailCardBlock($0) }
            ForEach(message.officeFileCards) { OfficeFileCardBlock($0) }
            ForEach(message.messageDraftCards) { card in
                MessageDraftCardBlock(card, canAct: canActOnDrafts) { action in
                    try await onMessageDraftAction(card, action)
                }
            }
            ForEach(message.questions) { question in
                QuestionBlock(question, showsNumberHints: question.id == numberedQuestionID) {
                    onChooseQuestion(question, $0)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-cards-block")
    }
}
