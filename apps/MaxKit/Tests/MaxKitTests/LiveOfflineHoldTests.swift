import XCTest
@testable import MaxKit

/// A short engine restart keeps the live view the owner was watching and
/// never opens one they were not; the rule is pure, so it is a unit test.
final class LiveOfflineHoldTests: XCTestCase {

    private let both: LiveOpenSurfaces = [.browser, .desktop]

    func testOfflineKeepsExactlyTheOpenSurfaces() {
        XCTAssertEqual(LiveOfflineHold.surfaces(open: both, phase: .offline), both)
        XCTAssertEqual(LiveOfflineHold.surfaces(open: .browser, phase: .offline), .browser)
        XCTAssertEqual(LiveOfflineHold.surfaces(open: .desktop, phase: .offline), .desktop)
    }

    func testOfflineNeverOpensASurfaceTheOwnerDidNotHaveOpen() {
        XCTAssertEqual(LiveOfflineHold.surfaces(open: [], phase: .offline), [])
        XCTAssertEqual(LiveOfflineHold.surfaces(open: [], phase: .connected), [])
    }

    func testUnavailableDropsEverySurface() {
        XCTAssertEqual(LiveOfflineHold.surfaces(open: both, phase: .unavailable), [])
    }

    func testTheLiveViewStaysOfflineOnlyWithSomethingOpen() {
        XCTAssertTrue(LiveOfflineHold.keepsLiveView(open: .browser, phase: .offline))
        XCTAssertTrue(LiveOfflineHold.keepsLiveView(open: .desktop, phase: .offline))
        XCTAssertFalse(LiveOfflineHold.keepsLiveView(open: [], phase: .offline))
    }

    func testTheLiveViewAlwaysShowsWhileConnectedAndNeverWhileUnavailable() {
        XCTAssertTrue(LiveOfflineHold.keepsLiveView(open: [], phase: .connected))
        XCTAssertTrue(LiveOfflineHold.keepsLiveView(open: both, phase: .connected))
        XCTAssertFalse(LiveOfflineHold.keepsLiveView(open: both, phase: .unavailable))
    }

    func testAnOpenStreamKeepsRetryingWhileOffline() {
        XCTAssertTrue(LiveOfflineHold.keepsRetrying(ownerClosed: false, phase: .offline))
        XCTAssertTrue(LiveOfflineHold.keepsRetrying(ownerClosed: false, phase: .connected))
    }

    func testAClosedStreamNeverRetries() {
        XCTAssertFalse(LiveOfflineHold.keepsRetrying(ownerClosed: true, phase: .offline))
        XCTAssertFalse(LiveOfflineHold.keepsRetrying(ownerClosed: true, phase: .connected))
    }

    func testAnUnavailableConnectionStopsRetrying() {
        XCTAssertFalse(LiveOfflineHold.keepsRetrying(ownerClosed: false, phase: .unavailable))
    }

    func testOpenStreamsResumeWhenMaxdIsBack() {
        XCTAssertTrue(LiveOfflineHold.resumes(from: .offline, to: .connected, open: .browser))
        XCTAssertTrue(LiveOfflineHold.resumes(from: .offline, to: .connected, open: both))
    }

    func testNothingResumesWithoutAnOpenSurfaceOrAnOfflineGap() {
        XCTAssertFalse(LiveOfflineHold.resumes(from: .offline, to: .connected, open: []))
        XCTAssertFalse(LiveOfflineHold.resumes(from: .connected, to: .connected, open: both))
        XCTAssertFalse(LiveOfflineHold.resumes(from: .unavailable, to: .connected, open: both))
        XCTAssertFalse(LiveOfflineHold.resumes(from: .connected, to: .offline, open: both))
    }
}
