import Foundation
import MaxKitShare
import XCTest
@testable import MaxKit

/// The wiring's coordinator (tasks 444, 673): no drain without
/// a bound client, a bound drain sends and bumps the revision
/// the roots refresh from, unbinding stops later triggers,
/// refused and blocked shares list and dismiss, and unpairing
/// or the owner erase clears the inbox.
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
        XCTAssertEqual(coordinator.problems.map(\.id), [payload.id])
        XCTAssertEqual(coordinator.problems.first?.summary, "a.pdf +1")
        XCTAssertFalse(coordinator.canRetry)
        await coordinator.retry(payload.id)  // unbound: row stays
        XCTAssertEqual(coordinator.problems.map(\.id), [payload.id])
    }

    func testRetryableRetryClearsRefusalAndSends() async throws {
        let payload = try keep("hi")
        try refuse(payload, ShareRefusal(code: .providerRefused, retryable: true))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.retry(payload.id)
        XCTAssertEqual(coordinator.problems, [])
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
        XCTAssertEqual(coordinator.problems.map(\.id), [payload.id])
        await coordinator.dismiss(payload.id)
        XCTAssertEqual(coordinator.problems, [])
        XCTAssertEqual(inbox.pending(), [])
    }

    /// Task 673: a corrupt or mismatched drain state lists as
    /// blocked — no refusal, so the row offers Dismiss only —
    /// and dismissing drops it while the other stays.
    func testBlockedSharesListAndDismiss() async throws {
        let corrupt = try keep("stuck")
        try Data("not json".utf8).write(
            to: directory.appending(path: corrupt.id.uuidString, directoryHint: .isDirectory)
                .appending(path: "drain.json"))
        let mismatched = try keep("other", files: ["a.pdf"])
        let wrong = ShareDrainState(conversationID: "c-1", messageID: UUID(),
                                    attachmentIDs: [])
        try JSONEncoder().encode(wrong).write(
            to: directory.appending(path: mismatched.id.uuidString, directoryHint: .isDirectory)
                .appending(path: "drain.json"))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        XCTAssertEqual(Set(coordinator.problems.map(\.id)), [corrupt.id, mismatched.id])
        XCTAssertEqual(coordinator.problems.map(\.refusal), [nil, nil])
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.retry(corrupt.id)  // blocked: never replayed
        XCTAssertEqual(Set(coordinator.problems.map(\.id)), [corrupt.id, mismatched.id])
        await coordinator.dismiss(corrupt.id)
        XCTAssertEqual(coordinator.problems.map(\.id), [mismatched.id])
        XCTAssertEqual(inbox.pending().map(\.id), [mismatched.id])
    }

    /// Task 673, the unpair path: every kept share goes —
    /// pending, refused and their files — the bound client is
    /// dropped, and the next pairing sends only its own shares.
    func testClearInboxDropsEveryShareAndUnbinds() async throws {
        try keep("pending", files: ["a.pdf"])
        let refused = try keep("refused")
        try refuse(refused, ShareRefusal(code: .tooLarge, retryable: false))
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        XCTAssertEqual(coordinator.problems.map(\.id), [refused.id])
        await coordinator.clearInbox()
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertEqual(coordinator.problems, [])
        XCTAssertFalse(coordinator.canRetry)
        await coordinator.drain()  // unbound: nothing sends
        var log = await fake.log
        XCTAssertTrue(log.isEmpty)
        let next = try keep("next pairing")
        coordinator.bind(calls: fake.calls, currentChat: { nil })
        await coordinator.drain()
        XCTAssertEqual(inbox.pending(), [])
        log = await fake.log
        // A new-chat share logs its chat create before the send; only
        // the next pairing's own send may appear, never the cleared ones.
        XCTAssertEqual(log.map(\.kind), ["create", "send"])
        XCTAssertEqual(log.compactMap(\.messageID), [next.id])
    }

    /// Task 673, the erase path mid-drain: the clear cancels
    /// the running drain before its upload and send, waits it
    /// out, and leaves an empty inbox — the share never lands
    /// in the erased engine.
    func testClearInboxDuringADrainStopsTheSend() async throws {
        try keep("secret", files: ["a.pdf"])
        let gate = DrainGate()
        let calls = ShareDrainCalls(
            createConversation: { await gate.hold(); return "c-1" },
            upload: { _, _, _, _ in await gate.recordUpload() },
            send: { _, _, _, _ in await gate.recordSend() })
        let coordinator = ShareDrainCoordinator(inbox: inbox)
        coordinator.bind(calls: calls, currentChat: { nil })
        let draining = Task { await coordinator.drain() }
        await gate.waitUntilEntered()
        let clearing = Task { await coordinator.clearInbox() }
        // The clear's prologue cancels and unbinds synchronously;
        // wait for it before letting the drain continue.
        for _ in 0..<1_000 where coordinator.canRetry { await Task.yield() }
        XCTAssertFalse(coordinator.canRetry)
        await gate.open()
        await clearing.value
        await draining.value
        let uploads = await gate.uploads
        let sends = await gate.sends
        XCTAssertEqual(uploads, 0)
        XCTAssertEqual(sends, 0)
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertEqual(coordinator.problems, [])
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

/// Holds a drain inside its first engine call until the test
/// lets it go, counting the uploads and sends that follow.
actor DrainGate {
    private(set) var uploads = 0
    private(set) var sends = 0
    private var entered = false
    private var isOpen = false
    private var enteredWaiter: CheckedContinuation<Void, Never>?
    private var openWaiter: CheckedContinuation<Void, Never>?

    func hold() async {
        entered = true
        enteredWaiter?.resume()
        enteredWaiter = nil
        if !isOpen {
            await withCheckedContinuation { openWaiter = $0 }
        }
    }

    func waitUntilEntered() async {
        if !entered {
            await withCheckedContinuation { enteredWaiter = $0 }
        }
    }

    func open() {
        isOpen = true
        openWaiter?.resume()
        openWaiter = nil
    }

    func recordUpload() { uploads += 1 }
    func recordSend() { sends += 1 }
}
