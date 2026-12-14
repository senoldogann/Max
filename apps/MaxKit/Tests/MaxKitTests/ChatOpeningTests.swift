import Foundation
import XCTest
@testable import MaxKit

/// Opening a chat fetches in one parallel round, and the reply stream's
/// retry budget counts only drops in a row.
final class ChatOpeningTests: XCTestCase {

    func testColdStartWithACacheIssuesItsThreeCallsTogether() async throws {
        let engine = FakeOpeningEngine(newestChat: "c1")

        let round = await fetchChatStart(cachedConversationID: "c1", calls: engine.calls)

        XCTAssertEqual(try round.server.get().apiVersion, 3)
        let opened = try XCTUnwrap(try round.opened.get())
        XCTAssertEqual(opened.id, "c1")
        XCTAssertEqual(opened.approvalMode, .askRisky)
        XCTAssertEqual(opened.messages.map(\.id), ["c1-m"])
        let calls = await engine.log.calls
        XCTAssertEqual(Set(calls), ["version", "list", "messages c1"])
        let peak = await engine.log.peakInFlight
        XCTAssertEqual(peak, 3)
    }

    func testColdStartWhenAnotherChatIsNewestLoadsThatChatNext() async throws {
        let engine = FakeOpeningEngine(newestChat: "c2")

        let round = await fetchChatStart(cachedConversationID: "c1", calls: engine.calls)

        let opened = try XCTUnwrap(try round.opened.get())
        XCTAssertEqual(opened.id, "c2")
        XCTAssertEqual(opened.messages.map(\.id), ["c2-m"])
        let calls = await engine.log.calls
        XCTAssertEqual(calls.last, "messages c2")
    }

    func testColdStartWithoutChatsOpensANewChat() async throws {
        let engine = FakeOpeningEngine(newestChat: nil)

        let round = await fetchChatStart(cachedConversationID: nil, calls: engine.calls)

        XCTAssertNil(try round.opened.get())
        let calls = await engine.log.calls
        XCTAssertEqual(Set(calls), ["version", "list"])
    }

    func testOpeningAChatLoadsItsMessagesAndModeTogether() async throws {
        let engine = FakeOpeningEngine(newestChat: "c1")

        let opening = try await fetchConversationOpening(id: "c1", calls: engine.calls)

        XCTAssertEqual(opening.opened.approvalMode, .askRisky)
        XCTAssertNil(opening.modeFailure)
        let calls = await engine.log.calls
        XCTAssertEqual(Set(calls), ["messages c1", "conversation c1"])
        let peak = await engine.log.peakInFlight
        XCTAssertEqual(peak, 2)
        XCTAssertFalse(calls.contains("list"))
    }

    func testStreamCountStartsAgainAfterAConnectionDeliveredAnEvent() {
        var failures = 0
        for _ in 1..<MaxClient.maxEventAttempts {
            failures = streamFailuresInARow(previous: failures, deliveredEvents: false)
        }
        XCTAssertEqual(failures, MaxClient.maxEventAttempts - 1)

        failures = streamFailuresInARow(
            previous: failures,
            deliveredEvents: streamDeliveredEvents(cursorAtOpen: "4", cursorNow: "9")
        )

        XCTAssertEqual(failures, 1)
    }

    func testReplayedStartedFrameIsNotProgress() {
        XCTAssertFalse(streamDeliveredEvents(cursorAtOpen: nil, cursorNow: nil))
        XCTAssertFalse(streamDeliveredEvents(cursorAtOpen: "4", cursorNow: "4"))
        XCTAssertTrue(streamDeliveredEvents(cursorAtOpen: nil, cursorNow: "1"))
        XCTAssertEqual(streamFailuresInARow(previous: 2, deliveredEvents: false), 3)
    }
}

/// The calls each fake request made, and how many ran at once at most.
private actor OpeningCallLog {
    private(set) var calls: [String] = []
    private(set) var peakInFlight = 0
    private var inFlight = 0

    /// Records one call for its whole duration. The pause keeps a call open
    /// long enough that calls started together are seen together.
    func run<Value: Sendable>(_ name: String, _ value: Value) async -> Value {
        calls.append(name)
        inFlight += 1
        peakInFlight = max(peakInFlight, inFlight)
        try? await Task.sleep(for: .milliseconds(100))
        inFlight -= 1
        return value
    }
}

/// An engine with two chats; `newestChat` is the one the list says is
/// newest, or nil for no chats at all.
private struct FakeOpeningEngine {
    let newestChat: String?
    let log = OpeningCallLog()

    var calls: ChatOpeningCalls {
        let log = log
        let listed = newestChat.map { [Self.conversation($0)] } ?? []
        return ChatOpeningCalls(
            serverInfo: {
                await log.run(
                    "version", VersionOut(apiVersion: 3, engineVersion: "test")
                )
            },
            conversations: { await log.run("list", listed) },
            conversation: { await log.run("conversation \($0)", Self.conversation($0)) },
            messages: { id in
                await log.run(
                    "messages \(id)",
                    [MessageOut(
                        id: "\(id)-m", conversationID: id, role: "user", text: "hi",
                        createdAt: "2026-12-10T05:00:00Z", failure: nil
                    )]
                )
            }
        )
    }

    static func conversation(_ id: String) -> ConversationOut {
        let json = #"{"id":"\#(id)","title":null,"created_at":"2026-12-10T04:00:00Z","approval_mode":"ask_risky","origin":"chat","title_kind":"literal","last_message_at":"2026-12-10T05:00:00Z"}"#
        do {
            return try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        } catch {
            preconditionFailure("the conversation fixture does not decode: \(error)")
        }
    }
}
