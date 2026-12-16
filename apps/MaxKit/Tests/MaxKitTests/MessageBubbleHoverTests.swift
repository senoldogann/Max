import SwiftUI
import XCTest
@testable import MaxKit

#if os(macOS)
    import AppKit
#endif

/// The message actions (task 263, chat dress; task 796 row).
@MainActor
final class MessageBubbleHoverTests: XCTestCase {

    private let message = ChatMessage(
        id: UUID(), role: .owner, text: "Book the table", date: Date(timeIntervalSince1970: 0), failure: nil
    )

    /// Found reading PR 489 while refreshing it onto main: the bubble's
    /// equality left the hover actions out, so an owner message whose
    /// run ended (it becomes revisable, and gains the `ellipsis` menu)
    /// kept the stale body without the button until the message changed.
    /// The review of PR 489 then found that `==` read the non-Sendable
    /// closures from a nonisolated context; it now compares two Bools
    /// stored at init, and these tests pin that they still track the menu.
    func testGainingTheHoverMenuRedrawsTheBubble() {
        let copyOnly = MessageBubble(message, hoverActions: MessageHoverActions(copy: {}))
        let withMenu = MessageBubble(
            message, hoverActions: MessageHoverActions(copy: {}, menu: { AnyView(EmptyView()) })
        )
        XCTAssertNotEqual(copyOnly, withMenu)
    }

    /// The same trigger as above, for a bubble that gains hover actions at all.
    func testGainingHoverActionsRedrawsTheBubble() {
        let none = MessageBubble(message)
        let some = MessageBubble(message, hoverActions: MessageHoverActions(copy: {}))
        XCTAssertNotEqual(none, some)
    }

    /// New closures on every screen body must not redraw the bubble.
    func testFreshClosuresKeepTheBubbleEqual() {
        let first = MessageBubble(message, hoverActions: MessageHoverActions(copy: {}))
        let second = MessageBubble(message, hoverActions: MessageHoverActions(copy: { _ = 1 }))
        XCTAssertEqual(first, second)
    }

    #if os(macOS)
        /// Task 796 follow-up, found in review of PR #878: the reserved
        /// action row added its height under every message, the owner's
        /// included. Only a reply reserves the row under its text; the
        /// owner's actions overlay beside the bubble, so giving the
        /// owner bubble actions must not change its height at all,
        /// while a reply's grows by the row.
        func testOnlyAReplyReservesTheActionRow() {
            let reply = ChatMessage(
                id: UUID(), role: .assistant, text: "Booked for Friday",
                date: Date(timeIntervalSince1970: 0), failure: nil
            )
            let actions = MessageHoverActions(copy: {})
            XCTAssertEqual(
                height(of: MessageBubble(message, hoverActions: actions)),
                height(of: MessageBubble(message)), accuracy: 0.5,
                "the owner bubble reserved an action row under it")
            XCTAssertGreaterThanOrEqual(
                height(of: MessageBubble(reply, hoverActions: actions))
                    - height(of: MessageBubble(reply)),
                28, "the reply did not reserve its action row")
        }

        private func height(of bubble: MessageBubble) -> CGFloat {
            NSHostingController(rootView: bubble.frame(width: 400)).view.fittingSize.height
        }
    #endif
}
