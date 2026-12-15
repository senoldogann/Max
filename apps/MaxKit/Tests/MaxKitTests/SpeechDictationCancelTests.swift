import XCTest
@testable import MaxKit

/// Task 498: a cancelled live capture ends its speech analyzer, so a `finish()` that threw
/// cannot leave the analyzer and its transcriber running after the dictation looks idle.
@MainActor
final class SpeechDictationCancelTests: XCTestCase {

    /// Counts the endings a cancelled capture asks for; no microphone, no analyzer.
    private actor CountingAnalyzer: SpeechAnalyzerEnding {
        private(set) var endCount = 0

        func endNow() async {
            endCount += 1
        }
    }

    func testACancelledCaptureEndsTheAnalyzer() async {
        let analyzer = CountingAnalyzer()
        endAnalyzerAfterCancel(analyzer)
        var count = 0
        // The ending runs on its own task, so wait for it rather than assume a turn.
        for _ in 0..<100 {
            count = await analyzer.endCount
            if count > 0 { break }
            await Task.yield()
        }
        XCTAssertEqual(count, 1, "a cancelled capture must end the analyzer, exactly once")
    }
}
