import XCTest
@testable import MaxKit

/// The launch rule of the welcome window (task 493): the window opens only
/// once the engine can read the grants and the read says a required grant
/// is missing. "Not read yet" and "the read failed" are unknown, never
/// incomplete.
final class OnboardingLaunchTests: XCTestCase {

    private let serving: [EngineInstallStage] = [
        .ready, .development, .restored("1.2.3"),
    ]
    private let notServing: [EngineInstallStage] = [
        .idle, .preparing, .starting, .awaitingApproval, .failed("no engine"),
    ]

    func testSetupCanReadGrantsOnlyWhenAnEngineServes() {
        for stage in serving {
            XCTAssertTrue(setupCanReadGrants(stage), "\(stage)")
        }
        for stage in notServing {
            XCTAssertFalse(setupCanReadGrants(stage), "\(stage)")
        }
    }

    /// The whole table: every stage, every read answer (nil = no successful
    /// read yet or the read failed) and both dismissal values.
    func testShouldOpenOnboardingForEveryStage() {
        let reads: [Bool?] = [nil, false, true]
        for stage in serving + notServing {
            for isComplete in reads {
                for dismissed in [false, true] {
                    let expected =
                        setupCanReadGrants(stage) && isComplete == false && !dismissed
                    XCTAssertEqual(
                        shouldOpenOnboarding(
                            stage: stage, isComplete: isComplete, dismissed: dismissed
                        ),
                        expected,
                        "stage \(stage), isComplete \(String(describing: isComplete)), dismissed \(dismissed)"
                    )
                }
            }
        }
    }

    /// The base rule opened the window whenever `isComplete` was false,
    /// which included `permissions == nil` before the first read or after a
    /// failed read. Unknown must never open it; only a succeeded read with a
    /// missing grant does.
    func testAnUnknownReadNeverOpensTheWindow() {
        for stage in serving {
            XCTAssertFalse(
                shouldOpenOnboarding(stage: stage, isComplete: nil, dismissed: false),
                "\(stage)"
            )
            XCTAssertTrue(
                shouldOpenOnboarding(stage: stage, isComplete: false, dismissed: false),
                "\(stage)"
            )
            XCTAssertFalse(
                shouldOpenOnboarding(stage: stage, isComplete: true, dismissed: false),
                "\(stage)"
            )
        }
    }

    /// Before the engine serves, even a read that says a grant is missing
    /// does not open the window: the launcher waits like the welcome window
    /// and Settings → Setup.
    func testANonServingStageNeverOpensTheWindow() {
        for stage in notServing {
            for isComplete in [nil, false, true] as [Bool?] {
                XCTAssertFalse(
                    shouldOpenOnboarding(
                        stage: stage, isComplete: isComplete, dismissed: false
                    ),
                    "\(stage)"
                )
            }
        }
    }

    func testADismissedWindowStaysClosed() {
        for stage in serving {
            for isComplete in [nil, false, true] as [Bool?] {
                XCTAssertFalse(
                    shouldOpenOnboarding(
                        stage: stage, isComplete: isComplete, dismissed: true
                    ),
                    "\(stage)"
                )
            }
        }
    }
}
