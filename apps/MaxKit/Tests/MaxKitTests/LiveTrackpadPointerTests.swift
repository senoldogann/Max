import CoreGraphics
import XCTest
@testable import MaxKit

final class LiveTrackpadPointerTests: XCTestCase {
    private let page = CGRect(x: 0, y: 0, width: 1, height: 1)

    func testMovingThePointerDoesNotPressAndATapClicksAtTheCursor() {
        var cursor = LiveTrackpadPointer()
        let event = cursor.move(
            by: CGSize(width: 20, height: -10), picture: CGSize(width: 100, height: 100),
            visible: page
        )
        XCTAssertEqual(event, .move(x: 0.7, y: 0.4))
        XCTAssertEqual(cursor.tap, liveTapEvents(x: 0.7, y: 0.4))
    }

    func testZoomedCursorCannotLeaveTheVisiblePage() {
        var cursor = LiveTrackpadPointer()
        let view = CGSize(width: 400, height: 100)
        let frame = CGSize(width: 400, height: 100)
        let zoom = LiveViewerZoom(magnification: 2, offset: CGSize(width: 100, height: 0))
        let visible = zoom.visiblePage(viewSize: view, frameSize: frame)
        XCTAssertEqual(visible, CGRect(x: 0.125, y: 0.25, width: 0.5, height: 0.5))
        XCTAssertEqual(
            cursor.move(
                by: CGSize(width: 1_000, height: -1_000),
                picture: CGSize(width: 800, height: 200), visible: visible
            ),
            .move(x: 0.625, y: 0.25)
        )
        XCTAssertNil(cursor.move(by: .zero, picture: .zero, visible: visible))
    }
}
