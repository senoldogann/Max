import SwiftUI

/// The composer's sizes, paddings and shadow (`Composer`), per platform:
/// the iPhone's raised surface and the Mac's floating pill of
/// `docs/mac-design.md`. Split out of the composer at the merge of task
/// 574's attachments, to keep the view file under 400 lines.
enum ComposerMetrics {
    /// The diameter of the round controls on the right.
    static let controlSize: CGFloat = 36

    /// The composer's height while the draft is one line: a touch target with 2 pt above
    /// and below it, or the Mac pill's 64 pt token.
    static var oneLineHeight: CGFloat {
        #if os(macOS)
            MaxTheme.Spacing.composerHeight
        #else
            MaxTheme.Spacing.minTouchTarget + 4
        #endif
    }

    /// The room above and below the controls: what centers the 44 pt touch
    /// target in the one-line height.
    static var verticalPadding: CGFloat {
        (oneLineHeight - MaxTheme.Spacing.minTouchTarget) / 2
    }

    /// The room after the trailing controls: 2 pt on iOS, and on the Mac
    /// the same inset the pill's height leaves above them, so the round
    /// send and mic sit concentrically in the pill's end.
    static var trailingPadding: CGFloat {
        #if os(macOS)
            verticalPadding
        #else
            2
        #endif
    }

    /// The field's text style: `macChatBody` on the Mac, `body` on iOS.
    static var fieldTextStyle: MaxTheme.TextStyle {
        #if os(macOS)
            .macChatBody
        #else
            .body
        #endif
    }

    /// The surface's corners: half the one-line height, capped at the card
    /// radius (task 669), so the Mac pill's 64 pt height does not leave a
    /// 32 pt radius on a grown draft. They stay this size as the draft
    /// grows; a capsule's corners would cut the first and last lines off.
    static let cornerRadius: CGFloat = min(
        oneLineHeight / 2, MaxTheme.Radius.composerMax
    )

    /// The room above and below the draft's text. With one line of body text the field
    /// is as tall as a touch target, so the first line keeps its place as lines are added
    /// and a long draft never touches the surface's top or bottom edge.
    static let fieldVerticalPadding: CGFloat = 11

    /// The surface shadow: the chrome circles' on iOS, the floating
    /// pills' softer one on the Mac.
    static var shadowOpacity: Double {
        #if os(macOS)
            MaxTheme.Shadow.pillOpacity
        #else
            MaxTheme.Shadow.circleOpacity
        #endif
    }

    static var shadowRadius: CGFloat {
        #if os(macOS)
            MaxTheme.Shadow.pillRadius
        #else
            MaxTheme.Shadow.circleRadius
        #endif
    }

    static var shadowY: CGFloat {
        #if os(macOS)
            MaxTheme.Shadow.pillY
        #else
            MaxTheme.Shadow.circleY
        #endif
    }
}
