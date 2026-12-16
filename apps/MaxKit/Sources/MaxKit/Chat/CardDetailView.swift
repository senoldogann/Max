import SwiftUI

/// The product detail (task 642): every card of one reply, one page at a
/// time, with page dots. The iPhone shows it full screen and pages with a
/// swipe; the Mac shows it as a sheet over the chat and pages with the
/// arrow keys and the chrome arrows (`docs/mac-design.md`, "Product
/// detail"). Links inside open in the in-app browser, presented from this
/// view so it stacks over the detail.
public struct CardDetailView: View {
    let list: CardList
    /// Where the cards' pictures load from: the chat session's loader.
    let images: CardImageLoader?
    let onBuy: (RichCard) -> Void
    let onReply: (RichCard) -> Void
    let onClose: () -> Void

    @State private var index: Int
    /// The Mac sheet takes the keyboard focus when it opens, so the arrow
    /// keys page at once.
    @FocusState private var focused: Bool

    public init(
        selection: CardDetailSelection,
        images: CardImageLoader?,
        onBuy: @escaping (RichCard) -> Void,
        onReply: @escaping (RichCard) -> Void,
        onClose: @escaping () -> Void
    ) {
        list = selection.list
        self.images = images
        self.onBuy = onBuy
        self.onReply = onReply
        self.onClose = onClose
        _index = State(initialValue: selection.index)
    }

    public var body: some View {
        VStack(spacing: 0) {
            header
            pager
            if list.cards.count > 1 {
                pagerBar
            }
        }
        .background(MaxTheme.ColorToken.background.color)
        .opensLinksInApp()
        .accessibilityIdentifier("card-detail")
        #if os(macOS)
            .frame(minWidth: 520, idealWidth: 560, minHeight: 620, idealHeight: 720)
            .focusable()
            .focusEffectDisabled()
            .focused($focused)
            .onAppear { focused = true }
            .onKeyPress(.leftArrow) { step(-1) }
            .onKeyPress(.rightArrow) { step(1) }
            .onExitCommand(perform: onClose)
        #endif
    }

    private var header: some View {
        HStack {
            Spacer()
            CardDetailRoundButton(icon: .close, label: localized("Close", table: "Shared"), action: onClose)
                .accessibilityIdentifier("card-detail-close")
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    /// The previous/next arrows at the bottom, exactly centred with
    /// the page dots between them (task 796): the two arrows are the
    /// same width, so the group centring keeps them equidistant from
    /// the centre. The iPhone also pages with a swipe, the Mac with
    /// the arrow keys; the arrows stop at either end on both.
    private var pagerBar: some View {
        HStack(spacing: 16) {
            CardDetailRoundButton(icon: .arrowLeft, label: localized("Previous card", table: "Chat")) { _ = step(-1) }
                .disabled(index == 0)
                .accessibilityIdentifier("card-detail-previous")
            CardPageDots(count: list.cards.count, index: index)
            CardDetailRoundButton(icon: .arrowRight, label: localized("Next card", table: "Chat")) { _ = step(1) }
                .disabled(index >= list.cards.count - 1)
                .accessibilityIdentifier("card-detail-next")
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 8)
    }

    @ViewBuilder
    private var pager: some View {
        #if os(iOS)
            TabView(selection: $index) {
                ForEach(Array(list.cards.enumerated()), id: \.element.id) { offset, card in
                    page(card, at: offset).tag(offset)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
        #else
            if list.cards.indices.contains(index) {
                page(list.cards[index], at: index)
                    .id(list.cards[index].id)
            }
        #endif
    }

    private func page(_ card: RichCard, at offset: Int) -> some View {
        CardDetailPage(
            card: card,
            index: offset,
            images: images,
            onBuy: { onBuy(card) },
            onReply: { onReply(card) }
        )
    }

    /// One page back or forward, stopping at both ends.
    private func step(_ by: Int) -> KeyPress.Result {
        let next = cardDetailStep(from: index, by: by, count: list.cards.count)
        guard next != index else { return .ignored }
        index = next
        return .handled
    }
}

/// The page dots under the detail: one per card, the current one in
/// `textPrimary`. VoiceOver reads "Card 2 of 5" instead of the dots.
struct CardPageDots: View {
    let count: Int
    let index: Int

    var body: some View {
        HStack(spacing: 8) {
            ForEach(0..<count, id: \.self) { dot in
                Circle()
                    .fill(
                        dot == index
                            ? MaxTheme.ColorToken.textPrimary.color
                            : MaxTheme.ColorToken.controlStroke.color
                    )
                    .frame(width: 7, height: 7)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(localized("Card \(index + 1) of \(count)", table: "Chat")))
        .accessibilityIdentifier("card-detail-dots")
    }
}
