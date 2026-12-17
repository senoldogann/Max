import Foundation
import XCTest
@testable import MaxKit

/// Task 961 (dot's review of #1143/#1145): the iOS viewers'
/// sheet `onDisappear` read mutable `shareItem` and capture
/// state, so an old sheet's callback delivered after a new
/// sheet registered named the new sheet and circumvented the
/// model's stale-presentation check. Each sheet body now
/// holds an immutable capture and the registry honours a
/// dismissal only for the registered capture.
final class LibrarySheetCaptureTests: XCTestCase {
    /// The regression: old dismissal after a new sheet is
    /// registered is inert and the new sheet stays open,
    /// even within one viewer presentation.
    func testAnOldSheetsDismissalAfterANewSheetRegistersIsInert() {
        let presentation = UUID()
        let old = LibrarySheetCapture(presentation: presentation)
        let new = LibrarySheetCapture(presentation: presentation)
        XCTAssertNotEqual(old.sheetID, new.sheetID,
                          "two sheets of one presentation share an identity")
        var registry = LibrarySheetRegistry()
        registry.register(old)
        registry.register(new)
        XCTAssertFalse(registry.dismiss(old),
                       "an old sheet's dismissal was honoured")
        XCTAssertEqual(registry.current, new,
                       "the new sheet did not stay open")
        XCTAssertTrue(registry.dismiss(new),
                      "the registered sheet's dismissal was refused")
        XCTAssertNil(registry.current)
    }

    /// A dismissal is consumed: delivering it twice, or
    /// naming a sheet that was never registered, is inert.
    func testADismissalIsConsumedOnce() {
        let capture = LibrarySheetCapture(presentation: UUID())
        var registry = LibrarySheetRegistry()
        XCTAssertFalse(registry.dismiss(capture),
                       "an unregistered sheet's dismissal was honoured")
        registry.register(capture)
        XCTAssertTrue(registry.dismiss(capture))
        XCTAssertFalse(registry.dismiss(capture),
                       "a duplicate dismissal was honoured")
        XCTAssertNil(registry.current)
    }
}
