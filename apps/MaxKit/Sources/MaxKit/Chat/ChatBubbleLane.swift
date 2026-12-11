import SwiftUI

/// A left- or right-aligned chat row. The 88% proposal caps long content without
/// stretching short bubbles; the Mac has a second cap for reading comfortably.
struct ChatBubbleLane: Layout {
    let trailing: Bool
    /// A bubble that carries cards takes the whole column: the cards need the
    /// width, and docs/rich-replies.md settles it that way.
    var fullWidth: Bool = false

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let content = subviews.first else { return .zero }
        let size = content.sizeThatFits(contentProposal(proposal.width))
        return CGSize(width: proposal.width ?? size.width, height: size.height)
    }

    func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        guard let content = subviews.first else { return }
        content.place(
            at: CGPoint(x: trailing ? bounds.maxX : bounds.minX, y: bounds.minY),
            anchor: trailing ? .topTrailing : .topLeading,
            proposal: contentProposal(bounds.width)
        )
    }

    private func contentProposal(_ availableWidth: CGFloat?) -> ProposedViewSize {
        let cap: CGFloat = 520
        if fullWidth {
            return ProposedViewSize(width: availableWidth ?? cap, height: nil)
        }
        return ProposedViewSize(width: min((availableWidth ?? cap / 0.88) * 0.88, cap), height: nil)
    }
}
