import Foundation
import XCTest
@testable import MaxKitShare

/// The drain's persisted state (task 444): the ids a retry reuses
/// and the refusal a relaunch keeps.
final class ShareDrainTests: XCTestCase {
    private var directory: URL!
    private var inbox: ShareInbox!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appending(path: "share-drain-\(UUID().uuidString)", directoryHint: .isDirectory)
        inbox = ShareInbox(directory: directory)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func payload(files: Int) -> SharePayload {
        // A fixed date: `Date()` may not survive the seconds-since-1970
        // round trip bit for bit, so a pending() equality would flake.
        SharePayload(
            createdAt: Date(timeIntervalSince1970: 10),
            target: .newChat, note: "", texts: ["hi"], urls: [],
            files: (0..<files).map {
                SharedFile(name: "\($0).pdf", contentType: "application/pdf", storedName: "\($0)-\($0).pdf")
            }
        )
    }

    func testDrainStateRoundTripsWithRefusal() throws {
        let payload = payload(files: 2)
        try inbox.keep(payload, fileData: [Data("a".utf8), Data("b".utf8)])
        XCTAssertNil(try inbox.drainState(for: payload))

        var state = ShareDrainState(payload: payload, conversationID: "c-1")
        XCTAssertEqual(state.messageID, payload.id)
        XCTAssertEqual(state.attachmentIDs.count, 2)
        XCTAssertEqual(Set(state.attachmentIDs).count, 2)
        state.refusal = ShareRefusal(reason: "Too large.", retryable: false)
        try inbox.saveDrainState(state, for: payload)
        XCTAssertEqual(try inbox.drainState(for: payload), state)
        // The payload still reads as pending beside its drain state.
        XCTAssertEqual(inbox.pending(), [payload])
    }

    func testDrainStateThatDoesNotMatchIsRefused() throws {
        let payload = payload(files: 1)
        try inbox.keep(payload, fileData: [Data()])
        let wrongMessage = ShareDrainState(conversationID: "c-1", messageID: UUID(), attachmentIDs: [UUID()])
        XCTAssertThrowsError(try inbox.saveDrainState(wrongMessage, for: payload))
        let wrongCount = ShareDrainState(conversationID: "c-1", messageID: payload.id, attachmentIDs: [])
        XCTAssertThrowsError(try inbox.saveDrainState(wrongCount, for: payload))
        XCTAssertNil(try inbox.drainState(for: payload))
    }

    func testCorruptDrainStateThrowsInsteadOfReadingAsAbsent() throws {
        let payload = payload(files: 0)
        try inbox.keep(payload, fileData: [])
        let folder = directory.appending(path: payload.id.uuidString, directoryHint: .isDirectory)
        try Data("not json".utf8).write(to: folder.appending(path: "drain.json"))
        XCTAssertThrowsError(try inbox.drainState(for: payload))
    }

    func testKeepRefusesTheDrainStateName() {
        let payload = SharePayload(
            target: .newChat, note: "", texts: [], urls: [],
            files: [SharedFile(name: "a", contentType: "text/plain", storedName: "drain.json")]
        )
        XCTAssertThrowsError(try inbox.keep(payload, fileData: [Data()]))
    }
}
