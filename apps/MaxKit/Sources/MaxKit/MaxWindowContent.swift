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
///
/// The minimum measurement does not always arrive as a zero proposal: a
/// zero width with no height asked for is the same question, and answering
/// it with the fitted height lets the zero-width wrap back in. That is how
/// the offline composer ended up below the window again (task 570, PR #432:
/// the window stayed 674 pt tall while its content laid out about 180 pt
/// taller, the offline line and the composer's long placeholder wrapped at
/// zero width, and the field sat at y 842). The ideal size (no width and no
/// height) and the maximum size (infinite) still get what the content
/// reports.
///
/// It takes one content view, the view the builder gives it (several views
/// become one `TupleView`). It measures that view and places only that one;
/// placing every subview would lay out views it never measured (task 382).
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
        return Self.reportedSize(proposal: proposal, fitted: fitted, minHeight: minHeight)
    }

    /// The size to report for a proposal, given what the content fitted:
    /// a finite height fills it (never below the floor), a zero width with
    /// no height is a minimum measurement and gets the floor, and the ideal
    /// and maximum proposals keep the fitted size.
    static func reportedSize(proposal: ProposedViewSize, fitted: CGSize, minHeight: CGFloat) -> CGSize {
        if let height = proposal.height {
            guard height.isFinite else { return fitted }
            return CGSize(width: fitted.width, height: max(height, minHeight))
        }
        guard proposal.width == 0 else { return fitted }
        return CGSize(width: fitted.width, height: minHeight)
    }

    public func placeSubviews(
        in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
        guard let content = subviews.first else { return }
        content.place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
    }
}
