import Foundation
import XCTest
@testable import MaxKitCore

final class RunEventTurnTests: XCTestCase {
    // Task 798: the engine's SSE response used to discard the retry marker
    // stored with the text delta. The HTTP regression checks this same fixture.
    func testMarkedTextDeltaDiffersFromAnOrdinaryAppend() throws {
        let fixture = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("MaxKitTests/Fixtures/text-delta-turn-start.json")
        let bytes = try Data(contentsOf: fixture)
        let marked = try JSONDecoder().decode(RunEvent.self, from: bytes)
        let oldEngine = Data(#"{"type":"text_delta","text":"\n\nCount: 12"}"#.utf8)
        let explicitlyFalse = Data(
            #"{"type":"text_delta","text":"\n\nCount: 12","starts_turn":false}"#.utf8
        )
        let append = try JSONDecoder().decode(RunEvent.self, from: oldEngine)

        XCTAssertEqual(append, .textDelta("\n\nCount: 12"))
        XCTAssertEqual(try JSONDecoder().decode(RunEvent.self, from: explicitlyFalse), append)
        XCTAssertEqual(marked, .textDelta("\n\nCount: 12", startsTurn: true))
        XCTAssertFalse(marked.isTerminal)
    }
}
