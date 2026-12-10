import SwiftUI

/// A left- or right-aligned chat row. The 88% proposal caps long content without
/// stretching short bubbles; the Mac has a second cap for reading comfortably.
struct ChatBubbleLane: Layout {
    let trailing: Bool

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
        return ProposedViewSize(width: min((availableWidth ?? cap / 0.88) * 0.88, cap), height: nil)
    }
}
