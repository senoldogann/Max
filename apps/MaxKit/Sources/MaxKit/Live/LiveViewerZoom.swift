import CoreGraphics
import Foundation

/// How many view points one stream pixel takes when the whole frame fits:
/// the smaller of the two axes, so nothing is cropped at fit.
///
/// Zero when either size is empty, which draws nothing rather than a guess.
public func liveViewerFitScale(viewSize: CGSize, frameSize: CGSize) -> CGFloat {
    guard viewSize.width > 0, viewSize.height > 0,
        frameSize.width > 0, frameSize.height > 0
    else { return 0 }
    return min(viewSize.width / frameSize.width, viewSize.height / frameSize.height)
}

/// Where the live picture sits in the full-screen viewer: the magnification
/// over its fit-to-view size and how far its center sits from the view's
/// center, both in view points.
///
/// A gesture's whole effect goes through one of these functions, with the
/// gesture input and the two sizes as the arguments, so how the viewer zooms,
/// stops and recenters is a unit test rather than something to try by hand on
/// the phone.
public struct LiveViewerZoom: Equatable, Sendable {
    /// Fit: the whole frame is on screen, and the viewer never shows less.
    public static let fitMagnification: CGFloat = 1

    /// How far past fit a pinch may go. 100% still stays reachable when the
    /// frame is so small that one stream pixel needs more than this.
    public static let maximumFitMultiple: CGFloat = 4

    /// 1 shows the whole frame.
    public private(set) var magnification: CGFloat

    /// How far the picture's center sits from the view's center, in view points.
    public private(set) var offset: CGSize

    public init(magnification: CGFloat, offset: CGSize) {
        self.magnification = magnification
        self.offset = offset
    }

    /// The whole frame, centered.
    public static let fit = LiveViewerZoom(magnification: fitMagnification, offset: .zero)

    /// The part of the full picture that is visible, in page fractions.
    func visiblePage(viewSize: CGSize, frameSize: CGSize) -> CGRect {
        let scale = liveViewerFitScale(viewSize: viewSize, frameSize: frameSize) * magnification
        let width = frameSize.width * scale
        let height = frameSize.height * scale
        guard width > 0, height > 0 else { return .zero }
        let origin = CGPoint(
            x: (viewSize.width - width) / 2 + offset.width,
            y: (viewSize.height - height) / 2 + offset.height
        )
        let viewport = CGRect(origin: .zero, size: viewSize)
        let clipped = CGRect(x: origin.x, y: origin.y, width: width, height: height)
            .intersection(viewport)
        guard !clipped.isEmpty else { return .zero }
        return CGRect(
            x: (clipped.minX - origin.x) / width, y: (clipped.minY - origin.y) / height,
            width: clipped.width / width, height: clipped.height / height
        )
    }

    /// Whether the whole frame is on screen.
    public var isAtFit: Bool {
        magnification <= Self.fitMagnification + Self.epsilon
    }

    /// The magnification that shows one stream pixel per view point.
    public func actualSizeMagnification(viewSize: CGSize, frameSize: CGSize) -> CGFloat {
        let fit = liveViewerFitScale(viewSize: viewSize, frameSize: frameSize)
        guard fit > 0 else { return Self.fitMagnification }
        return max(Self.fitMagnification, 1 / fit)
    }

    /// The top of the range: four times fit, or 100% when that needs more.
    public func maximumMagnification(viewSize: CGSize, frameSize: CGSize) -> CGFloat {
        max(Self.maximumFitMultiple, actualSizeMagnification(viewSize: viewSize, frameSize: frameSize))
    }

    /// The viewer after a pinch asked for `requested` magnification about
    /// `anchor`: the frame point under the anchor stays under it, and the
    /// offset is pulled back inside the frame's edges.
    public func zoomed(
        to requested: CGFloat, anchor: CGPoint, viewSize: CGSize, frameSize: CGSize
    ) -> LiveViewerZoom {
        let maximum = maximumMagnification(viewSize: viewSize, frameSize: frameSize)
        let magnification = min(max(requested, Self.fitMagnification), maximum)
        guard self.magnification > 0 else {
            return LiveViewerZoom(magnification: magnification, offset: .zero)
                .clamped(viewSize: viewSize, frameSize: frameSize)
        }
        let fromCenter = CGSize(
            width: anchor.x - viewSize.width / 2,
            height: anchor.y - viewSize.height / 2
        )
        let ratio = magnification / self.magnification
        let moved = CGSize(
            width: fromCenter.width - (fromCenter.width - offset.width) * ratio,
            height: fromCenter.height - (fromCenter.height - offset.height) * ratio
        )
        return LiveViewerZoom(magnification: magnification, offset: moved)
            .clamped(viewSize: viewSize, frameSize: frameSize)
    }

    /// The viewer after a pinch that asked for `factor` times the magnification
    /// it already had.
    public func zoomed(
        by factor: CGFloat, anchor: CGPoint, viewSize: CGSize, frameSize: CGSize
    ) -> LiveViewerZoom {
        zoomed(
            to: magnification * factor, anchor: anchor,
            viewSize: viewSize, frameSize: frameSize
        )
    }

    /// The viewer after a drag of `translation` points, stopped where the
    /// frame's edge meets the view's edge.
    public func panned(by translation: CGSize, viewSize: CGSize, frameSize: CGSize) -> LiveViewerZoom {
        LiveViewerZoom(
            magnification: magnification,
            offset: CGSize(
                width: offset.width + translation.width,
                height: offset.height + translation.height
            )
        )
        .clamped(viewSize: viewSize, frameSize: frameSize)
    }

    /// The viewer after a pinch and a drag end together: the pinch first, then
    /// the pan, always in that order. The picture shows this same value while
    /// the fingers are down, so lifting them lands exactly where it already is.
    /// The two do not commute above fit (a pan then a zoom scales the pan), so
    /// the order is the rule, not an accident of which gesture ends first.
    public func released(
        pinch factor: CGFloat, anchor: CGPoint, pan translation: CGSize,
        viewSize: CGSize, frameSize: CGSize
    ) -> LiveViewerZoom {
        zoomed(by: factor, anchor: anchor, viewSize: viewSize, frameSize: frameSize)
            .panned(by: translation, viewSize: viewSize, frameSize: frameSize)
    }

    /// A double tap at `anchor`: 100% about the tapped point from fit, and fit
    /// from anywhere else, so the text that was tapped stays under the finger.
    public func toggled(anchor: CGPoint, viewSize: CGSize, frameSize: CGSize) -> LiveViewerZoom {
        guard isAtFit else { return .fit }
        return zoomed(
            to: actualSizeMagnification(viewSize: viewSize, frameSize: frameSize),
            anchor: anchor,
            viewSize: viewSize,
            frameSize: frameSize
        )
    }

    /// The same magnification with the offset inside the frame's edges, for a
    /// view that changed size: a rotation, a split view, a resized sheet.
    public func clamped(viewSize: CGSize, frameSize: CGSize) -> LiveViewerZoom {
        let fit = liveViewerFitScale(viewSize: viewSize, frameSize: frameSize)
        let limitX = Self.offsetLimit(
            content: frameSize.width * fit * magnification, view: viewSize.width
        )
        let limitY = Self.offsetLimit(
            content: frameSize.height * fit * magnification, view: viewSize.height
        )
        return LiveViewerZoom(
            magnification: magnification,
            offset: CGSize(
                width: min(max(offset.width, -limitX), limitX),
                height: min(max(offset.height, -limitY), limitY)
            )
        )
    }

    /// The picture's scale in percent of its own pixels: 100 means one stream
    /// pixel per view point, 31 the fit-to-view size half a pixel per point.
    public func scalePercent(viewSize: CGSize, frameSize: CGSize) -> Int {
        let fit = liveViewerFitScale(viewSize: viewSize, frameSize: frameSize)
        guard fit > 0 else { return 100 }
        return Int((fit * magnification * 100).rounded())
    }

    /// How far the center may move on one axis: nothing while the picture is
    /// smaller than the view, half the overhang once it is larger.
    private static func offsetLimit(content: CGFloat, view: CGFloat) -> CGFloat {
        max(0, (content - view) / 2)
    }

    private static let epsilon: CGFloat = 0.001
}
