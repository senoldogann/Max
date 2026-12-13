import SwiftUI

/// The root of a resizable window's content: it fills whatever size the
/// window has and asks the window for at most `minHeight` of height.
///
/// A window scene takes its minimum size from its content: the size the
/// content reports for a zero proposal (macOS `contentMinSize`). A sentence
/// that wraps with `.fixedSize(horizontal: false, vertical: true)`, such as
/// the offline line under the composer or the "Max is not running" message,
/// reports its height wrapped at that zero width: one word per line, hundreds
/// of points. When such a screen appeared in an open window, the window grew
/// to that height, past the bottom of the screen, and kept it after the
/// screen went away (Mac UI tests `testOfflineLiveRecoversWhenMaxdRestarts`
/// and `testStoppedScreenTryAgainRecoversWhenMaxdStarts`, CI run 48966734928:
/// the 674 pt window grew to 966 and 984 pt on a 768 pt screen).
///
/// The width the content reports is kept, so the columns keep their own
/// minimum widths. Only the minimum height is replaced, so the window keeps
/// its size across state changes; inside it, each screen lays its text out at
/// the real width.
public struct MaxWindowContent: Layout {
    /// The shortest the window may become.
    public let minHeight: CGFloat

    public init(minHeight: CGFloat) {
        self.minHeight = minHeight
    }

    public func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let content = subviews.first else {
            return CGSize(width: proposal.width ?? 0, height: proposal.height ?? minHeight)
        }
        let fitted = content.sizeThatFits(proposal)
        guard let height = proposal.height, height.isFinite else { return fitted }
        return CGSize(width: fitted.width, height: max(height, minHeight))
    }

    public func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        for content in subviews {
            content.place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
        }
    }
}
