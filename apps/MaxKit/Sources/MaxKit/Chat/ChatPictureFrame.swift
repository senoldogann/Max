import SwiftUI

/// Lays one picture-shaped view out at `chatPictureSize` for the width
/// its bubble proposes (task 623): the picture's own shape, at most
/// `maxWidth` by `maxHeight`, and never wider than the lane. The
/// placeholder, the failed state's floor and the loaded picture all
/// go through it, so on a narrow iPhone the placeholder fits inside
/// its bubble and the loaded picture takes exactly its box.
struct ChatPictureFrame: Layout {
    let aspectRatio: Double
    let maxWidth: Double
    let maxHeight: Double

    func sizeThatFits(
        proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) -> CGSize {
        let size = chatPictureSize(
            aspectRatio: aspectRatio,
            maxWidth: maxWidth,
            maxHeight: maxHeight,
            laneWidth: proposal.width.map { Double($0) }
        )
        return CGSize(width: size.width, height: size.height)
    }

    func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        for subview in subviews {
            subview.place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
        }
    }
}
