import SwiftUI

extension View {
    /// The chat's result-card behavior (task 642): links open in the in-app
    /// browser, a card opens the product detail, and Reply and "Buy with
    /// Max" go through the session's reply target.
    func chatProductCards(session: ChatSession) -> some View {
        modifier(ChatProductCards(session: session))
    }
}

private struct ChatProductCards: ViewModifier {
    let session: ChatSession
    @State private var detail: CardDetailSelection?

    func body(content: Content) -> some View {
        content
            .environment(\.maxCardActions, actions)
            .opensLinksInApp()
        #if os(iOS)
            .fullScreenCover(item: $detail) { selection in
                detailView(selection)
            }
        #else
            .sheet(item: $detail) { selection in
                detailView(selection)
            }
        #endif
    }

    /// Built from the session and the binding alone, both safe to share,
    /// so the closures stay `Sendable` without capturing the modifier.
    private var actions: CardActions {
        let session = session
        let detail = $detail
        return CardActions(
            showDetail: { list, index in
                detail.wrappedValue = CardDetailSelection(list: list, index: index)
            },
            reply: { card, list in
                session.replyToCard(card, in: list)
            }
        )
    }

    private func detailView(_ selection: CardDetailSelection) -> some View {
        CardDetailView(
            selection: selection,
            onBuy: { card in
                detail = nil
                Task {
                    await session.buyWithMax(
                        card, in: selection.list,
                        language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
                    )
                }
            },
            onReply: { card in
                detail = nil
                session.replyToCard(card, in: selection.list)
            },
            onClose: { detail = nil }
        )
    }
}
