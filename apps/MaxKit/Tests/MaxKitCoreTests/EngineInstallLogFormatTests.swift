import Foundation
import MaxKitCore
import XCTest

/// Task 838: engine-install.log lines carry a UTC ISO timestamp and every install
/// ends with one parseable summary line.
final class EngineInstallLogFormatTests: XCTestCase {
    private let epoch = Date(timeIntervalSince1970: 0)

    func testEveryLogLineStartsWithTheUTCISOTimestamp() {
        let text = engineInstallLogText(
            "Health ok; observed version=1.\nInstall stopped:\r\nline three\n", at: epoch
        )
        XCTAssertEqual(
            text,
            "1970-01-01T00:00:00Z Health ok; observed version=1.\n"
                + "1970-01-01T00:00:00Z Install stopped:\n"
                + "1970-01-01T00:00:00Z line three\n"
        )
        XCTAssertEqual(engineInstallLogText("", at: epoch), "")
    }

    func testSummaryLineCarriesFromToMillisecondsAndOutcome() {
        let message = engineInstallSummaryMessage(
            from: "abc123", to: "def456", milliseconds: 1234, outcome: "ready"
        )
        XCTAssertEqual(
            engineInstallLogText(message, at: epoch),
            "1970-01-01T00:00:00Z Install summary: from=abc123 to=def456 ms=1234 outcome=ready\n"
        )
        let first = engineInstallSummaryMessage(
            from: nil, to: "def456", milliseconds: -5, outcome: "failed"
        )
        XCTAssertEqual(first, "Install summary: from=none to=def456 ms=0 outcome=failed")
        XCTAssertEqual(
            engineInstallSummaryMessage(from: " ", to: nil, milliseconds: 0, outcome: "refused"),
            "Install summary: from=none to=none ms=0 outcome=refused"
        )
    }

    func testChunksBecomeCompleteLinesIncludingTheFinalPartialLine() {
        var buffer = EngineInstallLogLineBuffer()
        XCTAssertEqual(buffer.consume(Data("first li".utf8)), [])
        XCTAssertEqual(
            buffer.consume(Data("ne\nsecond\r\nthird".utf8)), ["first line", "second"]
        )
        XCTAssertEqual(buffer.consume(Data(" part\n".utf8)), ["third part"])
        XCTAssertEqual(buffer.consume(Data("tail".utf8)), [])
        XCTAssertEqual(buffer.flush(), ["tail"])
        XCTAssertEqual(buffer.flush(), [])
    }
}
