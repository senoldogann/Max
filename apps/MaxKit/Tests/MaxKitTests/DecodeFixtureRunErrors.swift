import Foundation
import MaxKit
import XCTest

/// Compatibility copy is evaluated by the consuming build, not the engine that supplied the fixture.
enum DecodeFixtureApp {
    case current
    case baseline
}

func assertRunErrorCopy(_ failure: MessageFailureOut, fixture: String, app: DecodeFixtureApp) {
    let text = runErrorText(for: failure, locale: Locale(identifier: "en"))
    XCTAssertFalse(text.isEmpty, "\(fixture) formats as empty text")
    if case .baseline = app, failure.code.isUnknown {
        // Compare UTF-8 rather than Swift's canonically equivalent String equality: this is verbatim copy.
        XCTAssertEqual(
            Array(text.utf8), Array(failure.message.utf8),
            "\(fixture) must preserve the engine text for an unknown error code"
        )
    } else {
        XCTAssertFalse(failure.code.isUnknown, "\(fixture) is missing a known error code in the app")
        XCTAssertNotEqual(
            text, failure.message,
            "\(fixture) falls back to the engine text; the app words this pair itself"
        )
    }
}

/// Task 675: the pinned app must preserve even spacing and punctuation in a future code's text.
func assertUnknownRunErrorFallback() {
    let failure = MessageFailureOut(
        code: RunErrorCode(rawValue: "fixture_future_error"),
        message: "Engine fixture: Café  π.\nTry again.", errorDetail: nil
    )
    XCTAssertTrue(failure.code.isUnknown)
    assertRunErrorCopy(failure, fixture: "future-error", app: .baseline)
}
