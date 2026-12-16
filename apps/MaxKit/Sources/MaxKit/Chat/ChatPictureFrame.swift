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

extension ChatPictureFrame {
    /// Use the same fit before and after the conversation syncs. The
    /// decoded thumbnail, when present, supersedes missing or stale sizes.
    static func sentPhoto(pixelWidth: Int?, pixelHeight: Int?) -> Self {
        let size = sentPhotoSize(
            pixelWidth: pixelWidth, pixelHeight: pixelHeight, box: sentPhotoSide
        )
        return Self(
            aspectRatio: pictureAspectRatio(width: pixelWidth, height: pixelHeight) ?? 1,
            maxWidth: size.width, maxHeight: size.height
        )
    }

    /// Pictures in Max's replies keep their larger reading-column limits.
    static func reply(aspectRatio: Double) -> Self {
        #if os(macOS)
            Self(aspectRatio: aspectRatio, maxWidth: 360, maxHeight: 420)
        #else
            Self(aspectRatio: aspectRatio, maxWidth: 280, maxHeight: 340)
        #endif
    }
}

/// The square an owner's photo fits inside: 120 pt on the iPhone, 160 pt
/// on the Mac. A tap still opens it large.
private var sentPhotoSide: Double {
    #if os(macOS)
        160
    #else
        120
    #endif
}

/// A stale size on the wire must not limit the decoder to a tiny
/// preview. ImageIO still only needs the square's worth of pixels.
func sentPhotoThumbnailPixels(scale: CGFloat) -> Int {
    chatPictureThumbnailPixelSize(
        aspectRatio: nil, maxWidth: sentPhotoSide, maxHeight: sentPhotoSide, scale: Double(scale)
    )
}

/// The owner's photos in one bubble (task 791): left to right at their own
/// small sizes, wrapping to a new row when the next one would pass the
/// bubble's width, rows top-aligned.
struct ChatPictureFlow<Content: View>: View {
    @Environment(\.displayScale) private var displayScale
    @ViewBuilder let content: () -> Content

    var body: some View {
        ChatPictureFlowLayout(displayScale: displayScale) { content() }
    }
}

private struct ChatPictureFlowLayout: Layout {
    let displayScale: CGFloat
    let spacing: CGFloat = 6

    func sizeThatFits(
        proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) -> CGSize {
        let frames = rowFrames(proposal: proposal, subviews: subviews)
        return CGSize(
            width: sentPhotoPixelWidth(frames.map(\.maxX).max() ?? 0, scale: displayScale, rule: .up),
            height: frames.map(\.maxY).max() ?? 0
        )
    }

    func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        // The parent uses this same proposal when measuring. The
        // fitted bounds can be rounded, so they cannot decide wraps.
        let frames = rowFrames(proposal: proposal, subviews: subviews)
        for (subview, frame) in zip(subviews, frames) {
            subview.place(
                at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                anchor: .topLeading,
                proposal: ProposedViewSize(frame.size)
            )
        }
    }

    /// Each photo's frame from the top-left corner, wrapped at the width.
    private func rowFrames(proposal: ProposedViewSize, subviews: Subviews) -> [CGRect] {
        let width = proposal.width.map { sentPhotoPixelWidth($0, scale: displayScale, rule: .down) }
        let lane = ProposedViewSize(width: width, height: nil)
        let sizes = subviews.map { $0.sizeThatFits(lane) }
        return sentPhotoFrames(sizes: sizes, limit: width ?? .infinity, spacing: spacing)
    }
}
