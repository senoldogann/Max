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

    func testMillionByteLineStaysBoundedAndProducesOneTruncatedLine() throws {
        var buffer = EngineInstallLogLineBuffer()
        XCTAssertEqual(buffer.consume(Data(repeating: 0x61, count: 1_048_576)), [])
        let line = try XCTUnwrap(buffer.flush().first)
        XCTAssertEqual(line.count, 8_192 + " …[truncated]".count)
        XCTAssertTrue(line.hasPrefix(String(repeating: "a", count: 8_192)))
        XCTAssertTrue(line.hasSuffix(" …[truncated]"))
        XCTAssertLessThan(line.utf8.count, 8_300)
    }

    func testDroppedTailEndsAtTheNextNewlineAndTheNextLineIsWhole() {
        var buffer = EngineInstallLogLineBuffer()
        let lines = buffer.consume(Data((String(repeating: "a", count: 9_000) + "tail\nnext\n").utf8))
        XCTAssertEqual(lines.count, 2)
        XCTAssertEqual(lines[0].count, 8_192 + " …[truncated]".count)
        XCTAssertEqual(lines[1], "next")
    }

    func testEndlessOutputStopsAtTheTurnBudget() {
        var reads = 0
        let result = drainEngineInstallOutput(maxBytes: 12, maxReads: 100, readSize: 4) { _ in
            reads += 1
            return .bytes(Data(repeating: 0x61, count: 4))
        }
        XCTAssertEqual(result.outcome, .budgetReached)
        XCTAssertEqual(reads, 3)
        XCTAssertEqual(result.chunks.count, 3)
    }

    func testEndlessOutputStopsOnDeadlineAndCancellationBeforeTheNextRead() {
        for deadline in [true, false] {
            var reads = 0
            let result = drainEngineInstallOutput(
                maxBytes: 1_000, maxReads: 100, readSize: 4,
                isCancelled: { !deadline && reads >= 2 }, isPastDeadline: { deadline && reads >= 2 }
            ) { _ in
                reads += 1
                return .bytes(Data(repeating: 0x61, count: 4))
            }
            XCTAssertEqual(result.outcome, .stopped)
            XCTAssertEqual(reads, 2)
        }
    }

    func testSummaryLineStaysOneLineAfterTruncatedOutput() {
        var buffer = EngineInstallLogLineBuffer()
        _ = buffer.consume(Data(repeating: 0x61, count: 1_048_576))
        _ = buffer.flush()
        let summary = engineInstallLogText(
            engineInstallSummaryMessage(from: "old", to: "new", milliseconds: 12, outcome: "ready"),
            at: epoch
        )
        XCTAssertEqual(summary.filter { $0 == "\n" }.count, 1)
        XCTAssertEqual(summary, "1970-01-01T00:00:00Z Install summary: from=old to=new ms=12 outcome=ready\n")
    }
}
