import Foundation
import SwiftUI

/// Replying to a message (task 275, `docs/rich-replies.md` v1.4).
///
/// The stored reply keeps only ids; the quote the bubble and the
/// composer chip draw is resolved by the engine at read time, so a
/// deleted original reads "Original message was deleted" and no copy
/// of its words survives. The swipe geometry adapts Dot's
/// `ios/Next/App/Quote.swift` (item 1972, commit 1705c162): rightward
/// only, never from the back gesture's edge strip, horizontal must
/// beat vertical, rubber-banded, past the threshold it arms.

/// The ids a send carries, and the words the chip shows for them.
public struct ChatReplyTarget: Codable, Equatable, Hashable, Sendable {
    public var messageID: UUID
    public var itemID: String?
    public var optionID: String?
    public var cardURL: String?
    /// True when the owner wrote the target, so the chip names them.
    public var authorIsOwner: Bool
    /// The target's folded snippet, for the chip and the queued bubble.
    public var snippet: String

    public init(
        messageID: UUID, itemID: String? = nil, optionID: String? = nil,
        cardURL: String? = nil, authorIsOwner: Bool, snippet: String
    ) {
        self.messageID = messageID
        self.itemID = itemID
        self.optionID = optionID
        self.cardURL = cardURL
        self.authorIsOwner = authorIsOwner
        self.snippet = snippet
    }

    /// The wire ids, as the send body carries them.
    public var wire: ReplyToIn {
        ReplyToIn(
            messageID: engineMessageID(messageID), itemID: itemID,
            optionID: optionID, cardURL: cardURL
        )
    }
}

/// The quote a stored message draws above its text.
public struct ChatReplyQuote: Equatable, Hashable, Sendable {
    public var targetID: UUID?
    public var authorIsOwner: Bool
    public var snippet: String
    public var deleted: Bool
    /// The one card or option named, when the reply points at one.
    public var itemTitle: String?
    public var itemID: String?
    public var optionID: String?

    public init(
        targetID: UUID?, authorIsOwner: Bool, snippet: String,
        deleted: Bool, itemTitle: String? = nil,
        itemID: String? = nil, optionID: String? = nil
    ) {
        self.targetID = targetID
        self.authorIsOwner = authorIsOwner
        self.snippet = snippet
        self.deleted = deleted
        self.itemTitle = itemTitle
        self.itemID = itemID
        self.optionID = optionID
    }
}

extension ChatReplyQuote {
    init(_ out: ReplyToOut) {
        self.init(
            targetID: try? uuid(fromHex: out.messageID),
            authorIsOwner: out.author == "user",
            snippet: out.snippet,
            deleted: out.deleted,
            itemTitle: out.item?.title,
            itemID: out.itemID, optionID: out.optionID
        )
    }

    init(_ target: ChatReplyTarget) {
        self.init(
            targetID: target.messageID, authorIsOwner: target.authorIsOwner,
            snippet: target.snippet, deleted: false,
            itemID: target.itemID, optionID: target.optionID
        )
    }
}

/// The chip's snippet: whitespace folded, cut at 160 characters, the
/// same rule the engine resolves with.
public func replySnippet(_ text: String) -> String {
    let folded = text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    guard folded.count > 160 else { return folded }
    return String(folded.prefix(159)) + "…"
}

/// How far a rightward pull moves the bubble: nothing from the edge
/// strip or a mostly-vertical drag, rubber-banded past the threshold.
public func replySwipePull(startX: CGFloat, width: CGFloat, height: CGFloat) -> CGFloat {
    guard startX >= 32, width > 0, width > abs(height) * 1.5 else { return 0 }
    return 72 * (1 - exp(-width / 72))
}

/// Whether a pull has passed the arm threshold.
public func replySwipeArmed(_ pull: CGFloat) -> Bool {
    pull >= 44 * (1 - exp(-1))  // the rubber band's value at 44 pt of travel
}

/// The composer chip: who the reply answers, the snippet, and the way
/// out. One place for the pending target; the sent bubble's quote is
/// the other, and the chip leaves when the message queues.
struct ChatReplyChipRow: View {
    let target: ChatReplyTarget
    let onClear: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            MaxIcon.reply.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text(
                    target.authorIsOwner
                        ? localized("Replying to you") : localized("Replying to Max"),
                    style: .caption, color: .textSecondary
                )
                MaxTheme.verbatim(target.snippet, style: .caption)
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("chat-reply-chip")
            Button(action: onClear) {
                MaxIcon.close.view(size: 14)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Clear reply")))
            .accessibilityIdentifier("chat-reply-clear")
            #if os(macOS)
                .keyboardShortcut(.cancelAction)
            #endif
        }
        .padding(.leading, 12)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
    }
}

/// The quote inset above a sent message's text. Tapping it goes to
/// the original when it is still in the transcript.
struct ChatReplyQuoteView: View {
    let quote: ChatReplyQuote
    let onGoToOriginal: (() -> Void)?

    var body: some View {
        let content = HStack(alignment: .top, spacing: 8) {
            RoundedRectangle(cornerRadius: 1)
                .fill(MaxTheme.ColorToken.link.color)
                .frame(width: 2)
            VStack(alignment: .leading, spacing: 2) {
                if quote.deleted {
                    MaxTheme.text(
                        localized("Original message was deleted"),
                        style: .caption, color: .textSecondary
                    )
                } else {
                    MaxTheme.text(
                        quote.authorIsOwner ? localized("You") : localized("Max"),
                        style: .caption, color: .link
                    )
                    MaxTheme.verbatim(quote.itemTitle ?? quote.snippet, style: .caption)
                        .lineLimit(2)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(8)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color.opacity(0.6),
            in: RoundedRectangle(cornerRadius: 10, style: .continuous)
        )
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("chat-message-quote")
        if let onGoToOriginal, !quote.deleted {
            Button(action: onGoToOriginal) { content }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Go to original")))
        } else {
            content
        }
    }
}

/// Swipe right to reply (iOS; the Mac answers with the hover button,
/// the right-click menu and VoiceOver). The drag is simultaneous, so
/// scrolling and the long-press menu keep their gestures; a mostly
/// vertical drag moves nothing.
struct ReplySwipe: ViewModifier {
    let onReply: () -> Void
    @State private var pull: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content
            .offset(x: pull)
            .background(alignment: .leading) {
                if pull > 0 {
                    MaxIcon.reply.view(size: 20)
                        .foregroundStyle(
                            replySwipeArmed(pull)
                                ? MaxTheme.ColorToken.link.color
                                : MaxTheme.ColorToken.textSecondary.color
                        )
                        .padding(.leading, 8)
                        .accessibilityHidden(true)
                }
            }
            .simultaneousGesture(
                DragGesture(minimumDistance: 12)
                    .onChanged { value in
                        pull = replySwipePull(
                            startX: value.startLocation.x,
                            width: value.translation.width,
                            height: value.translation.height
                        )
                    }
                    .onEnded { _ in
                        if replySwipeArmed(pull) { onReply() }
                        if reduceMotion {
                            pull = 0
                        } else {
                            withAnimation(.spring(duration: 0.3)) { pull = 0 }
                        }
                    }
            )
    }
}
