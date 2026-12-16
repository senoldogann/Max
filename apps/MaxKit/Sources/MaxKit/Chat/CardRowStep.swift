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
