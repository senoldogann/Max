import Foundation
import XCTest
@testable import MaxKitCore

/// The SSE parser against recorded frames: comments, multi-line data,
/// ids before and after data, split chunks and resume offsets.
final class SSEParserTests: XCTestCase {

    func testSingleFrameWithIdAndEvent() {
        var parser = SSEParser()
        let frames = parser.feed(Data("id: 3\nevent: text_delta\ndata: {\"type\":\"text_delta\",\"text\":\"hi\"}\n\n".utf8))

        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames[0].id, "3")
        XCTAssertEqual(frames[0].event, "text_delta")
        XCTAssertEqual(frames[0].data, "{\"type\":\"text_delta\",\"text\":\"hi\"}")
    }

    func testCommentPingIsIgnored() {
        var parser = SSEParser()
        let frames = parser.feed(Data(": ping\n\nid: 1\ndata: hello\n\n".utf8))

        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames[0].id, "1")
        XCTAssertEqual(frames[0].data, "hello")
    }

    func testMultiLineDataJoinsWithNewline() {
        var parser = SSEParser()
        let frames = parser.feed(Data("data: line one\ndata: line two\n\n".utf8))

        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames[0].data, "line one\nline two")
    }

    func testIdAfterDataStillAttachesToFrame() {
        var parser = SSEParser()
        let frames = parser.feed(Data("data: hello\nid: 7\n\n".utf8))

        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames[0].id, "7")
        XCTAssertEqual(frames[0].data, "hello")
    }

    func testFrameWithoutDataIsDiscarded() {
        var parser = SSEParser()
        let frames = parser.feed(Data("id: 9\nevent: done\n\n".utf8))

        XCTAssertTrue(frames.isEmpty)
    }

    func testSplitChunksReassemble() {
        var parser = SSEParser()
        let first = parser.feed(Data("id: 4\ndata: {\"type\":".utf8))
        let second = parser.feed(Data("\"text_delta\"}\n\n".utf8))

        XCTAssertTrue(first.isEmpty)
        XCTAssertEqual(second.count, 1)
        XCTAssertEqual(second[0].id, "4")
        XCTAssertEqual(second[0].data, "{\"type\":\"text_delta\"}")
    }

    func testResumeReplaysEventsAfterLastId() {
        var parser = SSEParser()
        let recorded = Data((
            """
            id: 1
            event: text_delta
            data: {"type":"text_delta","text":"Hello "}

            id: 2
            event: text_delta
            data: {"type":"text_delta","text":"world"}

            id: 3
            event: done
            data: {"type":"done"}

            """ + "\n").utf8
        )
        let frames = parser.feed(recorded)

        XCTAssertEqual(frames.map(\.id), ["1", "2", "3"])
        XCTAssertEqual(frames.map(\.event), ["text_delta", "text_delta", "done"])
        let resumed = frames.filter { Int($0.id ?? "") ?? 0 > 1 }
        XCTAssertEqual(resumed.map(\.id), ["2", "3"])
    }

    func testCRLFLineEndings() {
        var parser = SSEParser()
        let frames = parser.feed(Data("id: 5\r\ndata: hi\r\n\r\n".utf8))

        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames[0].id, "5")
        XCTAssertEqual(frames[0].data, "hi")
    }

    func testFeedLineHandlesOneLineAtATime() {
        var parser = SSEParser()

        XCTAssertNil(parser.feedLine("id: 8"))
        XCTAssertNil(parser.feedLine("data: streamed"))
        let frame = parser.feedLine("")
        XCTAssertEqual(frame?.id, "8")
        XCTAssertEqual(frame?.data, "streamed")
    }
}
