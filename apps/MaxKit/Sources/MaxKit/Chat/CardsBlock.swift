import SwiftUI

/// The result cards under a reply (`docs/design/result-cards.md`, "Result cards").
///
/// One card keeps the full-width row: its picture tile (the item's picture,
/// the site's icon or its kind's outline icon, never a letter; task 882),
/// the title, the site, the price and a chevron. Two or more cards draw side by side in one horizontal row,
/// so a product list is scanned in place instead of stacking to the end of the screen; the next card peeks at the edge, dissolving
/// into a soft fade instead of a hard cut (task 851). Both platforms
/// settle on whole cards; the Mac also shows arrows on hover. A card is one button that opens the product detail (task 642)
/// when the chat provides `maxCardActions`, and its link otherwise.
public struct CardsBlock: View {
    private let list: CardList
    /// Where a card's fetched picture loads from, or nil in previews:
    /// every card then draws its kind's outline icon.
    private let images: CardImageLoader?

    @Environment(\.openURL) private var openURL
    @Environment(\.maxCardActions) private var actions
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The card width follows the body type size, so a card grows with
    /// Dynamic Type instead of clipping its title.
    @ScaledMetric(relativeTo: .body) private var scaledCardWidth: CGFloat = CardRowMetrics.width
    /// The sideways row's width, so a card at the largest type sizes stops
    /// growing at the phone's edge instead of running past it.
    @State private var rowWidth: CGFloat = 0
    /// The card the sideways row has scrolled to, for the Mac arrows.
    @State private var position: String?
    /// Whether the row sits at either end: a side fades only while more
    /// cards lie past it, and on the Mac an arrow never promises a scroll
    /// the content has no room for.
    @State private var atStart = true
    @State private var atEnd = false
    @State private var leadingStrength: CGFloat = 0
    @State private var trailingStrength: CGFloat = 1
    /// How far the row scrolls; infinite until it has been measured.
    @State private var maxOffset: CGFloat = .infinity
    #if os(macOS)
        @State private var hovering = false
        @FocusState private var rowFocused: Bool
        @FocusState private var focusedCard: String?
    #endif

    public init(_ list: CardList, images: CardImageLoader? = nil) {
        self.list = list
        self.images = images
    }

    private var look: CardRowLook {
        CardRowLook(cardCount: list.cards.count)
    }

    /// Whether any card in the row carries an image (task 683): it decides
    /// whether the row has a picture area or is compact text cards.
    private var rowHasImage: Bool {
        list.cards.contains { !($0.imageID ?? "").isEmpty }
    }

    private var pictureLook: CardPictureLook {
        CardPictureLook(rowHasImage: rowHasImage)
    }

    /// The scaled width, capped to the row: at accessibility sizes the phone
    /// shows one whole card rather than a card cut off by its own row.
    private var cardWidth: CGFloat {
        guard rowWidth > 0 else { return scaledCardWidth }
        return min(scaledCardWidth, rowWidth)
    }

    public var body: some View {
        switch look {
        case .singleRow:
            singleRow
        case .slider:
            slider
        }
    }

    // MARK: - One card: the v1 full-width row

    private var singleRow: some View {
        LazyVStack(spacing: 8) {
            ForEach(Array(list.cards.enumerated()), id: \.element.id) { index, card in
                Button {
                    activate(index)
                } label: {
                    row(card)
                }
                .buttonStyle(.maxPlain)
                // A button is already one element; its label replaces the
                // row's texts, so VoiceOver stops once per card.
                .accessibilityLabel(Text(spoken(card)))
                .accessibilityIdentifier("chat-card-\(index)")
                .cardReplyAction(card, in: list, actions: actions)
            }
        }
        .cardRowContainer(label: containerLabel)
    }

    private func row(_ card: RichCard) -> some View {
        HStack(spacing: 12) {
            CardTile(card: card, images: images, size: tileSize)
            VStack(alignment: .leading, spacing: 2) {
                Text(card.title)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .lineLimit(3)
                if !card.subtitle.isEmpty {
                    Text(card.subtitle)
                        .font(MaxTheme.TextStyle.caption.font)
                        .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                        .lineLimit(2)
                }
            }
            Spacer(minLength: 8)
            if !card.price.isEmpty {
                Text(card.price)
                    .font(MaxTheme.TextStyle.caption.font)
                    .monospacedDigit()
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
            }
            MaxIcon.disclosure.view(size: MaxTheme.Spacing.captionIconSize)
                .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                .accessibilityHidden(true)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .chatCardSurface()
    }

    private var tileSize: CGFloat {
        #if os(macOS)
            72
        #else
            64
        #endif
    }

    // MARK: - Two or more: the sideways row

    /// The row's soft edges: both ends on the Mac, where the side
    /// margins absorb the fade; on the iPhone only the trailing edge
    /// over the peeking card, so the settled card is never dimmed
    /// (task 851).
    private var fade: CardRowFade {
        #if os(macOS)
            CardRowFade(
                atStart: atStart, atEnd: atEnd,
                leadingStrength: leadingStrength, trailingStrength: trailingStrength)
        #else
            CardRowFade(
                atStart: atStart, atEnd: atEnd, leadingAllowed: false,
                trailingStrength: trailingStrength)
        #endif
    }

    private var slider: some View {
        ScrollView(.horizontal) {
            LazyHStack(alignment: .top, spacing: CardRowMetrics.spacing) {
                ForEach(Array(list.cards.enumerated()), id: \.element.id) { index, card in
                    Button {
                        activate(index)
                    } label: {
                        face(card)
                    }
                    .buttonStyle(.maxPlain)
                    #if os(macOS)
                        .focused($focusedCard, equals: card.id)
                        .overlay(alignment: .bottom) {
                            if focusedCard == card.id {
                                Capsule().fill(MaxTheme.ColorToken.textPrimary.color)
                                    .frame(width: 32, height: 2).allowsHitTesting(false)
                            }
                        }
                    #endif
                    .accessibilityLabel(Text(spoken(card)))
                    .accessibilityIdentifier("chat-card-\(index)")
                    .cardReplyAction(card, in: list, actions: actions)
                }
            }
            .scrollTargetLayout()
        }
        #if os(macOS)
            // The arrows sit in these margins (task 683): one arrow
            // target plus a breath each side. Content margins, not
            // padding, so an arrow step's anchor, the whole-card snap
            // and the margins all rest at the same offsets (task 851).
            .contentMargins(
                .horizontal, MaxTheme.Spacing.chromeButtonSize + 8, for: .scrollContent)
        #endif
        .scrollIndicators(.hidden)
        .scrollPosition(id: $position, anchor: .leading)
        .onGeometryChange(for: CGFloat.self, of: { $0.size.width }) { width in
            rowWidth = width
        }
        .onScrollGeometryChange(for: CardRowScroll.self, of: CardRowScroll.init) { _, edge in
            atStart = edge.atStart
            atEnd = edge.atEnd
            maxOffset = edge.maxOffset
            leadingStrength = edge.leadingStrength
            trailingStrength = edge.trailingStrength
        }
        // The soft edges (task 851): the peeking card dissolves over
        // 24 pt instead of ending in a hard line at the bounds. The
        // Mac's arrows overlay this masked row, solid over the fade.
        .mask {
            CardRowFadeMask(fade: fade, rowWidth: rowWidth)
        }
        #if os(iOS)
            // The phone settles on one card, with the next peeking past its
            // edge; a hard flick never leaves a card cut in half.
            .scrollTargetBehavior(.viewAligned)
        #else
            // The Mac rests on whole cards too (task 851), keeping the
            // arrows' side margins: see `CardRowSnapBehavior`.
            .scrollTargetBehavior(
                CardRowSnapBehavior(pitch: cardWidth + CardRowMetrics.spacing))
        #endif
        #if os(macOS)
            .onHover { hovering = $0 }
            .overlay(alignment: .leading) {
                arrow(.back, label: previousLabel, enabled: canStepBack, step: -1)
                    .padding(.leading, 4)
            }
            .overlay(alignment: .trailing) {
                arrow(.disclosure, label: nextLabel, enabled: canStepForward, step: 1)
                    .padding(.trailing, 4)
            }
            // The arrows are real buttons in the key loop; the row itself
            // also answers the arrow keys while it has focus.
            .focusable()
            .focused($rowFocused)
            .focusEffectDisabled()
            .onKeyPress(.leftArrow) {
                scroll(by: -1)
                return .handled
            }
            .onKeyPress(.rightArrow) {
                scroll(by: 1)
                return .handled
            }
        #endif
        .cardRowContainer(label: containerLabel)
    }

    /// One card of the sideways row: the picture area on top when the row
    /// has any image, then the title at most two lines, the price in
    /// headline and the site name in caption. A row with no image at all
    /// is compact text cards (task 683), each with a small kind icon tile.
    private func face(_ card: RichCard) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if pictureLook == .picture {
                CardPicture(card: card, images: images, iconSize: 40)
                    .frame(height: cardWidth * CardRowMetrics.pictureRatio)
            }
            VStack(alignment: .leading, spacing: 3) {
                if pictureLook == .compact {
                    CardTile(card: card, images: images, size: 36)
                        .padding(.bottom, 5)
                }
                Text(card.title)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .lineLimit(2, reservesSpace: true)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                // A blank line keeps every card in the row the same height,
                // so one card without a price never makes the row ragged.
                Text(card.price.isEmpty ? " " : card.price)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .monospacedDigit()
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .lineLimit(1)
                Text(card.subtitle.isEmpty ? " " : card.subtitle)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                    .lineLimit(1)
            }
            .padding(CardRowMetrics.textInset)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(width: cardWidth, alignment: .leading)
        .chatCardSurface()
        .clipShape(cardShape)
    }

    private var cardShape: RoundedRectangle {
        RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
    }

    // MARK: - The Mac's arrows

    #if os(macOS)
        /// The card at the row's leading edge, for a one-card step. It can
        /// lie past the last reachable card; `CardRowStep` clamps it.
        private var leadingIndex: Int {
            guard let position,
                let index = list.cards.firstIndex(where: { $0.id == position })
            else { return 0 }
            return index
        }

        private var canStepBack: Bool { !atStart }

        private var canStepForward: Bool { !atEnd }

        private var stepper: CardRowStep {
            CardRowStep(
                cardCount: list.cards.count,
                maxOffset: maxOffset,
                pitch: cardWidth + CardRowMetrics.spacing
            )
        }

        /// Moves the row one card, with no motion under Reduce Motion. The
        /// index stops at both ends, so the stored position always names a
        /// card the row can show at its leading edge.
        private func scroll(by step: Int) {
            guard !list.cards.isEmpty else { return }
            let target = stepper.target(from: leadingIndex, step: step)
            let id = list.cards[target].id
            guard id != position else { return }
            if reduceMotion {
                position = id
            } else {
                withAnimation(.easeOut(duration: 0.2)) { position = id }
            }
        }

        private func arrow(
            _ icon: MaxIcon, label: String, enabled: Bool, step: Int
        ) -> some View {
            CardArrowButton(
                icon: icon,
                label: label,
                enabled: enabled,
                hovering: hovering || rowFocused
            ) {
                scroll(by: step)
            }
        }
    #endif

    // MARK: - Spoken text

    private var containerLabel: String {
        String(localized: "Cards, \(list.cards.count)", table: "Chat", bundle: .module)
    }

    #if os(macOS)
        private var previousLabel: String {
            String(localized: "Previous card", table: "Chat", bundle: .module)
        }

        private var nextLabel: String {
            String(localized: "Next card", table: "Chat", bundle: .module)
        }
    #endif

    /// Title, site, price, then where the tap goes, so no card is silent.
    private func spoken(_ card: RichCard) -> String {
        var parts = [card.title]
        if !card.subtitle.isEmpty { parts.append(card.subtitle) }
        if !card.price.isEmpty { parts.append(card.price) }
        parts.append(
            actions == nil
                ? String(localized: "Open browser", table: "Shared", bundle: .module)
                : String(localized: "Show details", table: "Chat", bundle: .module)
        )
        return parts.joined(separator: ", ")
    }

    /// A tap opens the detail at this card; without the chat's actions, the
    /// link, which the in-app browser rule then opens.
    private func activate(_ index: Int) {
        if let actions {
            actions.showDetail(list, index)
        } else {
            openURL(list.cards[index].url)
        }
    }
}

/// One card's square picture tile: the shared `CardPicture` (task 882),
/// clipped and outlined as a card. Its kind icon scales with the tile.
private struct CardTile: View {
    let card: RichCard
    let images: CardImageLoader?
    let size: CGFloat

    var body: some View {
        CardPicture(card: card, images: images, iconSize: (size * 0.4).rounded())
            .frame(width: size, height: size)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                    .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
            )
    }
}

/// The row is one container in VoiceOver that says how many cards follow,
/// and one identifier a UI test finds it by.
private extension View {
    func cardRowContainer(label: String) -> some View {
        accessibilityElement(children: .contain)
            .accessibilityLabel(Text(label))
            .accessibilityIdentifier("chat-cards-row")
    }
}
