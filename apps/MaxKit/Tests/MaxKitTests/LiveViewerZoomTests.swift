import CoreGraphics
import XCTest
@testable import MaxKit

/// The full-screen viewer's zoom and pan rule: a pure function of the gesture
/// and the two sizes, so a pinch, a drag and a double tap land where they
/// should without a phone in hand.
final class LiveViewerZoomTests: XCTestCase {

    /// The phone in portrait, and the desktop the host sends at its cap.
    private let phone = CGSize(width: 393, height: 852)
    private let desktop = CGSize(width: 1280, height: 800)
    private let phoneCenter = CGPoint(x: 393 / 2, y: 852 / 2)

    // MARK: - Fit

    /// The desktop frame is wider than the phone: the width limits the fit, and
    /// the whole 16:10 frame sits inside the screen.
    func testFitTakesTheLimitingAxis() {
        XCTAssertEqual(
            liveViewerFitScale(viewSize: phone, frameSize: desktop),
            393 / 1280,
            accuracy: 0.000001
        )
        XCTAssertEqual(
            liveViewerFitScale(viewSize: phone, frameSize: CGSize(width: 800, height: 2000)),
            852 / 2000,
            accuracy: 0.000001
        )
    }

    func testAnEmptySizeFitsNothing() {
        XCTAssertEqual(
            liveViewerFitScale(viewSize: .zero, frameSize: desktop), 0, accuracy: 0.000001
        )
        XCTAssertEqual(
            liveViewerFitScale(viewSize: phone, frameSize: .zero), 0, accuracy: 0.000001
        )
    }

    func testFitIsTheWholeFrameCentered() {
        let zoom = LiveViewerZoom.fit
        XCTAssertTrue(zoom.isAtFit)
        XCTAssertEqual(zoom.magnification, 1)
        XCTAssertEqual(zoom.offset, .zero)
    }

    // MARK: - Pinch

    /// Pinching in below fit stops at fit, still centered: the viewer never
    /// shows less than the whole frame.
    func testPinchingInStopsAtFit() {
        let zoom = LiveViewerZoom.fit
            .zoomed(to: 0.4, anchor: CGPoint(x: 40, y: 60), viewSize: phone, frameSize: desktop)
        XCTAssertTrue(zoom.isAtFit)
        XCTAssertEqual(zoom.offset, .zero)
    }

    func testPinchStopsAtFourTimesFitOnALargeView() {
        let zoom = LiveViewerZoom.fit
            .zoomed(
                to: 100, anchor: CGPoint(x: 400, y: 500),
                viewSize: CGSize(width: 1200, height: 800), frameSize: desktop
            )
        XCTAssertEqual(zoom.magnification, LiveViewerZoom.maximumFitMultiple, accuracy: 0.000001)
    }

    /// The frame point under the fingers stays under them: pinching to twice
    /// the fit size at the left edge moves the picture right by exactly as
    /// much as the scale would otherwise slide it.
    func testPinchKeepsTheFramePointUnderTheAnchor() {
        let viewSize = CGSize(width: 400, height: 800)
        let frameSize = CGSize(width: 800, height: 400)
        let anchor = CGPoint(x: 100, y: 400)
        let zoom = LiveViewerZoom.fit.zoomed(
            to: 2, anchor: anchor, viewSize: viewSize, frameSize: frameSize
        )
        XCTAssertEqual(zoom.magnification, 2, accuracy: 0.000001)
        XCTAssertEqual(zoom.offset.width, 100, accuracy: 0.000001)
        XCTAssertEqual(zoom.offset.height, 0, accuracy: 0.000001)

        let fit = liveViewerFitScale(viewSize: viewSize, frameSize: frameSize)
        let before = (anchor.x - viewSize.width / 2) / fit
        let after = (anchor.x - viewSize.width / 2 - zoom.offset.width) / (fit * 2)
        XCTAssertEqual(after, before, accuracy: 0.000001)
    }

    func testZoomedByTheSameFactorGivesTheSameViewer() {
        let anchor = CGPoint(x: 120, y: 300)
        let once = LiveViewerZoom.fit.zoomed(
            by: 2, anchor: anchor, viewSize: phone, frameSize: desktop
        )
        let again = LiveViewerZoom.fit.zoomed(
            by: 2, anchor: anchor, viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(once, again)
    }

    // MARK: - Pan

    func testDragStopsAtTheFrameEdge() {
        let zoom = LiveViewerZoom.fit
            .zoomed(
                to: 4, anchor: CGPoint(x: phone.width / 2, y: phone.height / 2),
                viewSize: phone, frameSize: desktop
            )
            .panned(by: CGSize(width: 5000, height: 5000), viewSize: phone, frameSize: desktop)
        let content = CGSize(
            width: desktop.width * liveViewerFitScale(viewSize: phone, frameSize: desktop) * 4,
            height: desktop.height * liveViewerFitScale(viewSize: phone, frameSize: desktop) * 4
        )
        XCTAssertEqual(zoom.offset.width, (content.width - phone.width) / 2, accuracy: 0.000001)
        XCTAssertEqual(zoom.offset.height, (content.height - phone.height) / 2, accuracy: 0.000001)

        let back = zoom.panned(
            by: CGSize(width: -5000, height: -5000), viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(back.offset.width, -(content.width - phone.width) / 2, accuracy: 0.000001)
        XCTAssertEqual(back.offset.height, -(content.height - phone.height) / 2, accuracy: 0.000001)
    }

    /// A frame shorter than the view on one axis cannot be panned on it: it
    /// stays centered, so no black gap opens above or below the picture.
    func testDragKeepsAShortAxisCentered() {
        let zoom = LiveViewerZoom.fit.zoomed(
            to: 3.25, anchor: CGPoint(x: phone.width / 2, y: phone.height / 2),
            viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(zoom.offset.height, 0)
        let dragged = zoom.panned(
            by: CGSize(width: 0, height: 300), viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(dragged.offset.height, 0)
    }

    /// A smaller view pulls the offset back inside its own edges, so rotating
    /// or resizing the viewer never slides the picture off the screen.
    func testASmallerViewPullsTheOffsetBack() {
        let wide = CGSize(width: 1200, height: 1200)
        let saturated = LiveViewerZoom.fit
            .zoomed(to: 2, anchor: CGPoint(x: 600, y: 600), viewSize: wide, frameSize: desktop)
            .panned(by: CGSize(width: 5000, height: 0), viewSize: wide, frameSize: desktop)
        XCTAssertEqual(saturated.offset.width, 600, accuracy: 0.000001)

        let pulled = saturated.clamped(viewSize: phone, frameSize: desktop)
        let contentWidth = desktop.width * liveViewerFitScale(viewSize: phone, frameSize: desktop) * 2
        XCTAssertEqual(pulled.magnification, 2, accuracy: 0.000001)
        XCTAssertEqual(pulled.offset.width, (contentWidth - phone.width) / 2, accuracy: 0.000001)
        XCTAssertEqual(pulled.offset.height, 0, accuracy: 0.000001)
    }

    // MARK: - Double tap

    func testDoubleTapFromFitShowsActualPixels() {
        let zoom = LiveViewerZoom.fit.toggled(anchor: phoneCenter, viewSize: phone, frameSize: desktop)
        XCTAssertFalse(zoom.isAtFit)
        XCTAssertEqual(zoom.scalePercent(viewSize: phone, frameSize: desktop), 100)
    }

    func testDoubleTapFromZoomGoesBackToFit() {
        let zoomed = LiveViewerZoom.fit
            .zoomed(by: 2, anchor: CGPoint(x: 10, y: 10), viewSize: phone, frameSize: desktop)
        let fitted = zoomed.toggled(anchor: phoneCenter, viewSize: phone, frameSize: desktop)
        XCTAssertTrue(fitted.isAtFit)
        XCTAssertEqual(fitted.offset, .zero)
    }

    /// The tapped text stays under the finger: the double tap zooms about the
    /// tapped point, not the view's center.
    func testDoubleTapZoomsAboutTheTappedPoint() {
        let tap = CGPoint(x: 300, y: 426)
        let zoom = LiveViewerZoom.fit.toggled(anchor: tap, viewSize: phone, frameSize: desktop)
        let fit = liveViewerFitScale(viewSize: phone, frameSize: desktop)
        let fromCenter = tap.x - phone.width / 2
        let frameXBefore = fromCenter / fit
        let frameXAfter = (fromCenter - zoom.offset.width) / (fit * zoom.magnification)
        XCTAssertEqual(frameXAfter, frameXBefore, accuracy: 0.000001)
        XCTAssertNotEqual(zoom.offset.width, 0, "a center zoom would leave the offset at zero")
    }

    /// 100% beats the four-times-fit stop: a 5K frame needs thirteen times fit
    /// before one stream pixel is one view point, and the double tap must get
    /// there.
    func testDoubleTapReachesActualSizeOnAFiveKFrame() {
        let fiveK = CGSize(width: 5120, height: 2880)
        let zoom = LiveViewerZoom.fit.toggled(anchor: phoneCenter, viewSize: phone, frameSize: fiveK)
        XCTAssertEqual(
            zoom.magnification, 1 / liveViewerFitScale(viewSize: phone, frameSize: fiveK),
            accuracy: 0.000001
        )
        XCTAssertEqual(zoom.scalePercent(viewSize: phone, frameSize: fiveK), 100)
    }

    // MARK: - Release

    /// A pinch and a drag end together: the commit is the pinch, then the pan,
    /// which is what the picture shows while the fingers are down.
    func testReleaseCommitsThePinchThenThePan() {
        let start = LiveViewerZoom.fit
            .zoomed(by: 2, anchor: phoneCenter, viewSize: phone, frameSize: desktop)
        let anchor = CGPoint(x: 300, y: 300)
        let pan = CGSize(width: 40, height: 0)

        let released = start.released(
            pinch: 1.5, anchor: anchor, pan: pan, viewSize: phone, frameSize: desktop
        )
        let expected = start
            .zoomed(by: 1.5, anchor: anchor, viewSize: phone, frameSize: desktop)
            .panned(by: pan, viewSize: phone, frameSize: desktop)
        XCTAssertEqual(released, expected)
    }

    /// Why the order is a rule: above fit, a pan then a zoom is another
    /// picture, because the zoom scales the pan too. Committing in whichever
    /// order the fingers happened to lift would jump.
    func testThePanAndThePinchDoNotCommute() {
        let start = LiveViewerZoom.fit
            .zoomed(by: 2, anchor: phoneCenter, viewSize: phone, frameSize: desktop)
        let anchor = CGPoint(x: 300, y: 300)
        let pan = CGSize(width: 40, height: 0)

        let released = start.released(
            pinch: 1.5, anchor: anchor, pan: pan, viewSize: phone, frameSize: desktop
        )
        let panThenZoom = start
            .panned(by: pan, viewSize: phone, frameSize: desktop)
            .zoomed(by: 1.5, anchor: anchor, viewSize: phone, frameSize: desktop)
        XCTAssertNotEqual(released.offset.width, panThenZoom.offset.width, accuracy: 0.5)
    }

    // MARK: - Readout

    func testTheReadoutIsTheScaleOverTheFramesOwnPixels() {
        let fit = LiveViewerZoom.fit
        XCTAssertEqual(fit.scalePercent(viewSize: phone, frameSize: desktop), 31)
        let actual = fit.toggled(anchor: phoneCenter, viewSize: phone, frameSize: desktop)
        XCTAssertEqual(actual.scalePercent(viewSize: phone, frameSize: desktop), 100)
        let double = fit.zoomed(
            by: 2, anchor: CGPoint(x: phone.width / 2, y: phone.height / 2),
            viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(double.scalePercent(viewSize: phone, frameSize: desktop), 61)
        let furthest = fit.zoomed(
            to: 100, anchor: CGPoint(x: phone.width / 2, y: phone.height / 2),
            viewSize: phone, frameSize: desktop
        )
        XCTAssertEqual(furthest.magnification, LiveViewerZoom.maximumFitMultiple, accuracy: 0.000001)
        XCTAssertEqual(furthest.scalePercent(viewSize: phone, frameSize: desktop), 123)
    }
}
