import Foundation
import MaxKitShare
import XCTest
@testable import MaxKit

/// The wiring's coordinator (task 444): no drain without a bound
/// client, a bound drain sends and bumps the revision the roots
/// refresh from, unbinding stops later triggers, and refused
/// shares list, retry only where they can pass, and dismiss.
@MainActor
final class ShareDrainCoordinatorTests: XCTestCase {
    private var directory: URL!
    private var inbox: ShareInbox!
    private var fake: FakeDrainCalls!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory.appending(
            path: "share-coordinator-\(UUID().uuidString)", directoryHint: .isDirectory)
        inbox = ShareInbox(directory: directory)
        fake = FakeDrainCalls(inbox: inbox)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    @discardableResult
    private func keep(_ text: String, target: ShareTarget = .newChat,
                      files: [String] = []) throws -> SharePayload {
        let payload = SharePayload(
            target: target, note: "", texts: [text], urls: [],
            files: files.map {
                SharedFile(name: $0, contentType: "application/pdf", storedName: $0)
            })
        try inbox.keep(payload, fileData: files.map { _ in Data("x".utf8) })
        return payload
    }

    /// A payload already refused, as a past drain left it.
    private func refuse(_ payload: SharePayload, _ refusal: ShareRefusal) throws {
        var state = ShareDrainState(payload: payload, conversationID: "c-1")
        state.refusal = refusal
        try inbox.saveDrainState(state, for: payload)
    }

    func testUnboundDrainSendsNothing() async throws {
        try keep("hi")
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        await coordinator.drain()
        XCTAssertEqual(inbox.pending().count, 1)
        XCTAssertEqual(coordinator.sentRevision, 0)
        let log = await fake.log
        XCTAssertTrue(log.isEmpty)
    }

    func testBoundDrainSendsAndBumpsRevisionOnce() async throws {
        try keep("one")
        try keep("two")
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.drain()
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertEqual(coordinator.sentRevision, 1)
        await coordinator.drain()  // empty inbox: no second bump
        XCTAssertEqual(coordinator.sentRevision, 1)
    }

    func testCurrentChatTargetReadsTheOpenChatAtDrainTime() async throws {
        try keep("hi", target: .currentChat)
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.drain()  // no chat open: the share waits
        XCTAssertEqual(inbox.pending().count, 1)
        coordinator.bind(calls: fake.calls, currentChat: { "c-open" })
        await coordinator.drain()
        XCTAssertEqual(inbox.pending(), [])
        let log = await fake.log
        XCTAssertEqual(log.map(\.conversationID), ["c-open"])
    }

    func testRefusedListedFromInboxWithoutBinding() async throws {
        let payload = try keep("hi", files: ["a.pdf", "b.pdf"])
        try refuse(payload, ShareRefusal(code: .tooLarge, retryable: false))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        XCTAssertEqual(coordinator.refused.map(\.id), [payload.id])
        XCTAssertEqual(coordinator.refused.first?.summary, "a.pdf +1")
        XCTAssertFalse(coordinator.canRetry)
        await coordinator.retry(payload.id)  // unbound: row stays
        XCTAssertEqual(coordinator.refused.map(\.id), [payload.id])
    }

    func testRetryableRetryClearsRefusalAndSends() async throws {
        let payload = try keep("hi")
        try refuse(payload, ShareRefusal(code: .providerRefused, retryable: true))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.retry(payload.id)
        XCTAssertEqual(coordinator.refused, [])
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertEqual(coordinator.sentRevision, 1)
        let log = await fake.log
        XCTAssertEqual(log.map(\.kind), ["send"])  // same chat, replayed ids
        XCTAssertEqual(log.first?.conversationID, "c-1")
        XCTAssertEqual(log.first?.messageID, payload.id)
    }

    func testNonRetryableRetryLeavesTheRowAndDismissDropsIt() async throws {
        let payload = try keep("hi")
        try refuse(payload, ShareRefusal(code: .tooLarge, retryable: false))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.retry(payload.id)
        XCTAssertEqual(coordinator.refused.map(\.id), [payload.id])
        await coordinator.dismiss(payload.id)
        XCTAssertEqual(coordinator.refused, [])
        XCTAssertEqual(inbox.pending(), [])
    }

    func testUnbindStopsLaterTriggers() async throws {
        try keep("hi")
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        coordinator.unbind()
        await coordinator.drain()
        XCTAssertEqual(inbox.pending().count, 1)
        let log = await fake.log
        XCTAssertTrue(log.isEmpty)
    }
}
