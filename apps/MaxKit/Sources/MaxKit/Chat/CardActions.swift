import SwiftUI

/// What a result card does beyond its link (task 642): a tap opens the
/// product detail at that card, and "Reply to this card" sets the reply
/// chip. The chat screen provides them through the environment, so the
/// cards need no callbacks threaded through every bubble; a card drawn
/// without them (a preview) opens its link.
public struct CardActions: Sendable {
    public var showDetail: @MainActor @Sendable (CardList, Int) -> Void
    public var reply: @MainActor @Sendable (RichCard, CardList) -> Void

    public init(
        showDetail: @escaping @MainActor @Sendable (CardList, Int) -> Void,
        reply: @escaping @MainActor @Sendable (RichCard, CardList) -> Void
    ) {
        self.showDetail = showDetail
        self.reply = reply
    }
}

extension EnvironmentValues {
    @Entry public var maxCardActions: CardActions? = nil
}

/// The cards of one reply the detail view pages through, and the card it
/// opened at.
public struct CardDetailSelection: Identifiable, Hashable, Sendable {
    public let list: CardList
    public let index: Int
    public var id: String { "\(list.id):\(index)" }

    public init(list: CardList, index: Int) {
        self.list = list
        self.index = min(max(0, index), max(0, list.cards.count - 1))
    }
}

/// The page the detail shows after one step, stopping at both ends.
func cardDetailStep(from index: Int, by step: Int, count: Int) -> Int {
    guard count > 0 else { return 0 }
    return min(max(0, index + step), count - 1)
}

extension View {
    /// "Reply to this card" in the context menu and as a VoiceOver action,
    /// so a card's reply is never only a gesture.
    func cardReplyAction(_ card: RichCard, in list: CardList, actions: CardActions?) -> some View {
        let label = String(localized: "Reply to this card", table: "Chat", bundle: .module)
        return contextMenu {
            if let actions {
                Button {
                    actions.reply(card, list)
                } label: {
                    Label { Text(verbatim: label) } icon: { MaxIcon.reply.image }
                }
                .accessibilityIdentifier("chat-card-reply")
            }
        }
        .accessibilityActions {
            if let actions {
                Button(label) { actions.reply(card, list) }
            }
        }
    }
}
