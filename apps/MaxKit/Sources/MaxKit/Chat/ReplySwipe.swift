import SwiftUI

/// Swipe right to reply on the iPhone (task 275,
/// `docs/rich-replies.md`, "The gesture and the chip"), adapted from
/// Dot's `ios/Next/App/Quote.swift` (item 1972, commit 1705c162;
/// nav-gesture fix 023123e7): rightward only, never from the back
/// gesture's edge strip, direction decided when the finger first
/// moves, rubber-banded, armed past the threshold. iOS only; the Mac
/// answers with hover, menu and shortcut (slice 2).

/// The back gesture's edge strip: a pull that starts this close to the
/// window's leading edge is the back swipe, never a reply.
let replySwipeEdgeStrip: CGFloat = 32

/// Whether a pan becomes the reply swipe, decided once as the finger
/// first moves (task 790): clearly rightward, mostly horizontal by its
/// velocity, and away from the edge strip. Anything else fails at once
/// and leaves the touch to the scroll view, so scrolling starts freely.
func replySwipeBegins(startX: CGFloat, velocity: CGSize) -> Bool {
    startX >= replySwipeEdgeStrip && velocity.width > 0
        && velocity.width > abs(velocity.height) * DrawerSwipe.horizontalBias
}

/// How far a rightward pull moves the bubble, rubber-banded.
func replySwipePull(startX: CGFloat, width: CGFloat, height: CGFloat) -> CGFloat {
    guard startX >= replySwipeEdgeStrip, width > 0, width > abs(height) * DrawerSwipe.horizontalBias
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

#if os(iOS)
    /// The swipe itself: a UIKit pan (`HorizontalPan`) that only begins
    /// for a rightward pull, so the transcript's scroll and the long-press
    /// menu keep their gestures.
    struct ReplySwipe: ViewModifier {
        let onReply: () -> Void
        @State private var pull: CGFloat = 0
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
                .gesture(
                    HorizontalPan(
                        begins: { startX, velocity in
                            replySwipeBegins(startX: startX, velocity: velocity)
                        },
                        onChange: { pan in
                            pull = replySwipePull(
                                startX: pan.startX,
                                width: pan.translation.width,
                                height: pan.translation.height
                            )
                        },
                        onEnd: { _ in settle() }
                    )
                )
                // A pan cut short may never end; never leave the bubble offset.
                .onDisappear { pull = 0 }
        }

        private func settle() {
            if replySwipeArmed(pull) { onReply() }
            if reduceMotion {
                pull = 0
            } else {
                withAnimation(.spring(duration: 0.3)) { pull = 0 }
            }
        }
    }
#endif
