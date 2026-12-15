import SwiftUI
import XCTest
@testable import MaxKit

/// The mini player's stream registration (task 579). Found in review of
/// PR #479: the player called `start()` again on every inactive-to-active
/// change without a `stop()` in between, so the shared model's owner count
/// only grew and the browser stream or desktop capture never ended. These
/// tests replay the player's lifecycle through the lease and count the
/// owners the way the shared models do.
final class LiveMiniStreamLeaseTests: XCTestCase {

    /// One owner count per stream, fed by the lease's steps exactly as the
    /// player feeds `start()` and `stop()`.
    private struct Models {
        var browser = LiveStreamOwners()
        var desktop = LiveStreamOwners()
        var registers = 0
        var unregisters = 0

        mutating func apply(_ steps: [LiveMiniStreamLease.Step]) {
            for step in steps {
                switch step {
                case .register(.browser): _ = browser.acquire(); registers += 1
                case .register(.desktop): _ = desktop.acquire(); registers += 1
                case .unregister(.browser): _ = browser.release(); unregisters += 1
                case .unregister(.desktop): _ = desktop.release(); unregisters += 1
                }
            }
        }
    }

    func testInactiveToActiveKeepsOneRegistration() {
        var lease = LiveMiniStreamLease()
        var models = Models()
        models.apply(lease.want(.browser))
        for _ in 0..<5 {
            models.apply(lease.scenePhaseChanged(to: .inactive, kind: .browser))
            models.apply(lease.scenePhaseChanged(to: .active, kind: .browser))
        }
        XCTAssertEqual(models.registers, 1)
        XCTAssertEqual(models.browser.count, 1)
        models.apply(lease.release())
        XCTAssertEqual(models.browser.count, 0, "the stream never stopped")
        XCTAssertEqual(models.registers, models.unregisters)
    }

    func testBackgroundHandsBackAndActiveOwnsAgainOnce() {
        var lease = LiveMiniStreamLease()
        var models = Models()
        models.apply(lease.want(.desktop))
        models.apply(lease.scenePhaseChanged(to: .inactive, kind: .desktop))
        models.apply(lease.scenePhaseChanged(to: .background, kind: .desktop))
        XCTAssertEqual(models.desktop.count, 0, "capture kept running in the background")
        models.apply(lease.scenePhaseChanged(to: .inactive, kind: .desktop))
        models.apply(lease.scenePhaseChanged(to: .active, kind: .desktop))
        models.apply(lease.scenePhaseChanged(to: .active, kind: .desktop))
        XCTAssertEqual(models.desktop.count, 1)
        models.apply(lease.release())
        XCTAssertEqual(models.desktop.count, 0)
        XCTAssertEqual(models.registers, 2)
        XCTAssertEqual(models.registers, models.unregisters)
    }

    func testSwitchingPicturesHandsTheOldOneBack() {
        var lease = LiveMiniStreamLease()
        var models = Models()
        models.apply(lease.want(.browser))
        models.apply(lease.want(.desktop))
        XCTAssertEqual(models.browser.count, 0)
        XCTAssertEqual(models.desktop.count, 1)
        XCTAssertEqual(lease.held, .desktop)
        models.apply(lease.release())
        models.apply(lease.release())
        XCTAssertEqual(models.desktop.count, 0)
        XCTAssertEqual(models.registers, models.unregisters)
    }

    func testRepeatedWantAndDisappearAfterBackgroundAddNothing() {
        var lease = LiveMiniStreamLease()
        var models = Models()
        models.apply(lease.want(.browser))
        models.apply(lease.want(.browser))
        models.apply(lease.scenePhaseChanged(to: .background, kind: .browser))
        // The player disappears while backgrounded: nothing left to hand back.
        models.apply(lease.release())
        XCTAssertEqual(models.registers, 1)
        XCTAssertEqual(models.unregisters, 1)
        XCTAssertEqual(models.browser.count, 0)
        XCTAssertNil(lease.held)
    }
}
