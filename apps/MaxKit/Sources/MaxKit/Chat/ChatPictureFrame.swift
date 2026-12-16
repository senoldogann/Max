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

/// The box one bubble picture draws in: at most `maxWidth` by `maxHeight`
/// points, its own shape kept inside it by `ChatPictureFrame`.
public struct ChatPictureBox: Equatable, Sendable {
    let maxWidth: Double
    let maxHeight: Double

    /// A picture in Max's reply: the reply's content width on the iPhone,
    /// a step larger in the Mac's reading column.
    public static var reply: ChatPictureBox {
        #if os(macOS)
            ChatPictureBox(maxWidth: 360, maxHeight: 420)
        #else
            ChatPictureBox(maxWidth: 280, maxHeight: 340)
        #endif
    }

    /// A photo the owner sent (task 791): small in their bubble, its shape
    /// fitted in a `sentPhotoSide` square and never stretched past its pixels.
    public static func sentPhoto(_ picture: ChatPicture) -> ChatPictureBox {
        let size = sentPhotoSize(
            pixelWidth: picture.width, pixelHeight: picture.height, box: sentPhotoSide
        )
        return ChatPictureBox(maxWidth: size.width, maxHeight: size.height)
    }
}

/// The square an owner's photo fits inside: 120 pt on the iPhone, 160 pt
/// on the Mac. A tap still opens it large.
var sentPhotoSide: Double {
    #if os(macOS)
        160
    #else
        120
    #endif
}

/// The owner's photos in one bubble (task 791): left to right at their own
/// small sizes, wrapping to a new row when the next one would pass the
/// bubble's width, rows top-aligned.
struct ChatPictureFlow: Layout {
    let spacing: CGFloat

    func sizeThatFits(
        proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) -> CGSize {
        let frames = rowFrames(proposal: proposal, subviews: subviews)
        return CGSize(
            width: frames.map(\.maxX).max() ?? 0, height: frames.map(\.maxY).max() ?? 0
        )
    }

    func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        let frames = rowFrames(proposal: ProposedViewSize(bounds.size), subviews: subviews)
        for (subview, frame) in zip(subviews, frames) {
            subview.place(
                at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                proposal: ProposedViewSize(frame.size)
            )
        }
    }

    /// Each photo's frame from the top-left corner, wrapped at the width.
    private func rowFrames(proposal: ProposedViewSize, subviews: Subviews) -> [CGRect] {
        let limit = proposal.width ?? .infinity
        let sizes = subviews.map { $0.sizeThatFits(ProposedViewSize(width: proposal.width, height: nil)) }
        var frames: [CGRect] = []
        var origin = CGPoint.zero
        var rowHeight: CGFloat = 0
        for size in sizes {
            if origin.x > 0, origin.x + size.width > limit {
                origin = CGPoint(x: 0, y: origin.y + rowHeight + spacing)
                rowHeight = 0
            }
            frames.append(CGRect(origin: origin, size: size))
            origin.x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return frames
    }
}
