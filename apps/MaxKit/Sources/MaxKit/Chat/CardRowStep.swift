import CoreGraphics

/// The sideways row's measurements. The card width is the `@ScaledMetric`
/// base, so the row follows Dynamic Type; the rest is fixed on purpose.
enum CardRowMetrics {
    #if os(macOS)
        static let width: CGFloat = 196
    #else
        static let width: CGFloat = 172
    #endif
    static let spacing: CGFloat = 12
    static let textInset: CGFloat = 12
    /// How far a fading edge of the row takes to reach solid (task 851).
    static let fadeWidth: CGFloat = 24
    /// Picture height against the card width.
    static let pictureRatio: CGFloat = 0.66
}

/// Where the Mac's sideways card row moves on an arrow key or arrow button
/// (`docs/mac-design.md`, "Result cards").
///
/// The row scrolls by setting the card at its leading edge. Near the end the
/// scroll view stops at its last offset, so the last cards can never sit at
/// the leading edge; stepping past the last card that can would only change
/// the stored position, and the next step back would then move nothing on
/// screen. The step clamps the index to the first card at the start and to
/// the last reachable leading card at the end (task 627).
struct CardRowStep: Equatable, Sendable {
    let cardCount: Int
    /// The highest index that can sit at the row's leading edge.
    let lastLeading: Int

    /// - Parameters:
    ///   - maxOffset: how far the row scrolls, content width minus the
    ///     visible width; infinite until the row has been measured.
    ///   - pitch: one card's width plus the spacing to the next.
    init(cardCount: Int, maxOffset: CGFloat, pitch: CGFloat) {
        self.cardCount = max(cardCount, 0)
        let lastCard = max(self.cardCount - 1, 0)
        guard maxOffset.isFinite, pitch > 0 else {
            lastLeading = lastCard
            return
        }
        // A card a point short of the end still counts as the end, so a
        // rounding remainder never adds a step that moves nothing.
        let steps = ((max(maxOffset, 0) - 1) / pitch).rounded(.up)
        lastLeading = min(max(Int(steps), 0), lastCard)
    }

    /// The index `index` stands for on screen, within both ends.
    func clamped(_ index: Int) -> Int {
        min(max(index, 0), lastLeading)
    }

    /// The leading card after one step of `step` cards from `index`; the
    /// same index at either end.
    func target(from index: Int, step: Int) -> Int {
        clamped(clamped(index) + step)
    }
}

/// Which ends of the sideways row fade out (task 851): a side fades only
/// while more cards lie past it, so a row at rest on its first card never
/// dims that card, and a row that fits never fades at all.
struct CardRowFade: Equatable, Sendable {
    let leading: Bool
    let trailing: Bool
    /// How far each fade has come in, 0...1, so it ramps with the scroll
    /// instead of popping on at the first point past an end.
    let leadingStrength: CGFloat
    let trailingStrength: CGFloat

    init(
        atStart: Bool, atEnd: Bool, leadingAllowed: Bool = true,
        leadingStrength: CGFloat = 1, trailingStrength: CGFloat = 1
    ) {
        leading = leadingAllowed && !atStart
        trailing = !atEnd
        self.leadingStrength = min(max(leadingStrength, 0), 1)
        self.trailingStrength = min(max(trailingStrength, 0), 1)
    }

    /// The mask gradient's stops as (location, opacity) pairs across the
    /// row: clear at a fading edge, solid `CardRowMetrics.fadeWidth` in,
    /// solid everywhere else. Pure, so the fade state is testable without
    /// a snapshot (task 851).
    func stops(rowWidth: CGFloat) -> [(location: CGFloat, opacity: CGFloat)] {
        guard rowWidth > 0 else { return [(0, 1), (1, 1)] }
        let fade = min(CardRowMetrics.fadeWidth / rowWidth, 0.5)
        var stops: [(location: CGFloat, opacity: CGFloat)] = []
        if leading {
            stops.append((0, 1 - leadingStrength))
            stops.append((fade, 1))
        } else {
            stops.append((0, 1))
        }
        if trailing {
            stops.append((1 - fade, 1))
            stops.append((1, 1 - trailingStrength))
        } else {
            stops.append((1, 1))
        }
        return stops
    }
}

/// Where the Mac's sideways row comes to rest (task 851): on a whole card,
/// never with one sliced at the edge. The rest offsets are whole card
/// pitches from the start, plus the very end, whose last offset is rarely
/// a whole pitch; the nearest of those wins.
enum CardRowSnap {
    static func snapped(offset: CGFloat, pitch: CGFloat, maxOffset: CGFloat) -> CGFloat {
        let end = max(maxOffset, 0)
        guard pitch > 0, end > 0 else { return 0 }
        let clamped = min(max(offset, 0), end)
        let nearestPitch = (clamped / pitch).rounded() * pitch
        let candidates = [min(nearestPitch, end), end]
        return candidates.min { abs($0 - clamped) < abs($1 - clamped) } ?? clamped
    }
}
