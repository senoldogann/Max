import SwiftUI
import XCTest
@testable import MaxKit

/// The Mac hover actions beside a bubble (task 263, chat dress).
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
}
