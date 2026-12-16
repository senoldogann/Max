import SwiftUI

/// Swipe right to reply on the iPhone (task 275,
/// `docs/rich-replies.md`, "The gesture and the chip"), adapted from
/// Dot's `ios/Next/App/Quote.swift` (item 1972, commit 1705c162;
/// nav-gesture fix 023123e7): rightward only, never from the back
/// gesture's edge strip, axis locked on the first movement,
/// rubber-banded, armed past the threshold. iOS only; the Mac
/// answers with hover, menu and shortcut (slice 2).

/// How far a rightward pull moves the bubble, rubber-banded.
func replySwipePull(startX: CGFloat, width: CGFloat, height: CGFloat) -> CGFloat {
    guard startX >= 32, width > 0, width > abs(height) * DrawerSwipe.horizontalBias
    else { return 0 }
    return 72 * (1 - exp(-width / 72))
}

/// Whether a pull passed the arm threshold (44 pt of travel).
func replySwipeArmed(_ pull: CGFloat) -> Bool {
    pull >= 72 * (1 - exp(-44 / 72))
}

/// Attaches the swipe only where Reply is offered, and only on iOS.
struct ReplySwipeGate: ViewModifier {
    let enabled: Bool
    let onReply: () -> Void

    func body(content: Content) -> some View {
        #if os(iOS)
            if enabled {
                content.modifier(ReplySwipe(onReply: onReply))
            } else {
                content
            }
        #else
            content
        #endif
    }
}

/// The message menu, attached only when it has something in it.
struct MessageMenu<Menu: View>: ViewModifier {
    let shown: Bool
    @ViewBuilder let menu: () -> Menu

    func body(content: Content) -> some View {
        if shown {
            content.contextMenu { menu() }
        } else {
            content
        }
    }
}

/// The swipe itself, simultaneous so scrolling and the long-press
/// menu keep their gestures.
struct ReplySwipe: ViewModifier {
    let onReply: () -> Void
    @State private var pull: CGFloat = 0
    @State private var axis: DrawerSwipeAxis = .undecided
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content
            .offset(x: pull)
            .background(alignment: .leading) {
                if pull > 0 {
                    MaxIcon.reply.view(size: 20)
                        .foregroundStyle(
                            replySwipeArmed(pull)
                                ? MaxTheme.ColorToken.link.color
                                : MaxTheme.ColorToken.textSecondary.color
                        )
                        .padding(.leading, 8)
                        .accessibilityHidden(true)
                }
            }
            .simultaneousGesture(
                DragGesture(minimumDistance: 12)
                    .onChanged { value in
                        axis = DrawerSwipe.axis(
                            locked: axis,
                            translationWidth: value.translation.width,
                            translationHeight: value.translation.height
                        )
                        pull = axis == .horizontal
                            ? replySwipePull(
                                startX: value.startLocation.x,
                                width: value.translation.width,
                                height: value.translation.height
                            )
                            : 0
                    }
                    .onEnded { _ in
                        if replySwipeArmed(pull) { onReply() }
                        axis = .undecided
                        if reduceMotion {
                            pull = 0
                        } else {
                            withAnimation(.spring(duration: 0.3)) { pull = 0 }
                        }
                    }
            )
            // A cancelled drag may never end; never leave the bubble offset.
            .onDisappear {
                pull = 0
                axis = .undecided
            }
    }
}
