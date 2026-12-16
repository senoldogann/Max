import Foundation
import MaxKitShare
import XCTest
@testable import MaxKit

/// The share drain engine (task 444): state before network, replay
/// without duplicates, refusals skipped, transient failures stop.
final class ShareDrainEngineTests: XCTestCase {
    private var directory: URL!
    private var inbox: ShareInbox!
    private var fake: FakeDrainCalls!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory.appending(
            path: "share-drain-\(UUID().uuidString)", directoryHint: .isDirectory)
        inbox = ShareInbox(directory: directory)
        fake = FakeDrainCalls(inbox: inbox)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func drain(current: String? = nil) -> ShareDrain {
        ShareDrain(inbox: inbox, calls: fake.calls, currentConversationID: { current })
    }

    @discardableResult
    private func keep(
        _ text: String, files: Int = 0, target: ShareTarget = .newChat,
        at seconds: TimeInterval = 0
    ) throws -> SharePayload {
        let payload = SharePayload(
            createdAt: Date(timeIntervalSince1970: seconds), target: target,
            note: "", texts: [text], urls: [],
            files: (0..<files).map {
                SharedFile(name: "\($0).pdf", contentType: "application/pdf",
                           storedName: "\($0)-\($0).pdf") })
        try inbox.keep(payload, fileData: (0..<files).map { Data("\($0)".utf8) })
        return payload
    }

    func testSendsWithStatePersistedBeforeUpload() async throws {
        let payload = try keep("hi", files: 2)
        let report = await drain().drain()
        XCTAssertEqual(report.sent, [payload.id])
        XCTAssertEqual(inbox.pending(), [])
        let log = await fake.log
        XCTAssertEqual(log.map(\.kind), ["create", "upload", "upload", "send"])
        XCTAssertTrue(log[1].statePersisted)
        XCTAssertEqual(log[3].conversationID, "c-new")
        XCTAssertEqual(log[3].messageID, payload.id)
        XCTAssertEqual(log[3].attachmentIDs,
                       [log[1].attachmentID, log[2].attachmentID].compactMap { $0 })
        XCTAssertEqual(log[3].text, "hi")
    }

    func testCurrentChatTargetUsesTheOpenChat() async throws {
        try keep("hi", target: .currentChat)
        let report = await drain(current: "c-open").drain()
        XCTAssertEqual(report.sent.count, 1)
        let log = await fake.log
        XCTAssertEqual(log.map(\.kind), ["send"])
        XCTAssertEqual(log.first?.conversationID, "c-open")
    }

    func testLostAnswerReplaysWithTheSameIDs() async throws {
        let payload = try keep("hi", files: 1)
        await fake.failSendOnce(URLError(.timedOut))
        let first = await drain().drain()
        XCTAssertTrue(first.deferred)
        XCTAssertEqual(inbox.pending(), [payload])
        let second = await drain().drain()
        XCTAssertEqual(second.sent, [payload.id])
        let log = await fake.log
        XCTAssertEqual(log.filter { $0.kind == "create" }.count, 1)
        let uploads = log.filter { $0.kind == "upload" }
        XCTAssertEqual(uploads.count, 2)
        XCTAssertEqual(uploads[0].attachmentID, uploads[1].attachmentID)
        XCTAssertEqual(log.filter { $0.kind == "send" }.map(\.messageID),
                       [payload.id, payload.id] as [UUID?])
    }

    func testRefusalIsRecordedAndTheQueueMovesOn() async throws {
        let refused = try keep("big", files: 1, at: 0)
        let newer = try keep("later", at: 10)
        await fake.failUpload(MaxClientError.http(statusCode: 413, body: "{}"))
        let report = await drain().drain()
        XCTAssertEqual(report.refused, [refused.id])
        XCTAssertEqual(report.sent, [newer.id])
        let state = try XCTUnwrap(inbox.drainState(for: refused))
        XCTAssertEqual(state.refusal, ShareRefusal(code: .tooLarge, retryable: false))
        XCTAssertEqual(inbox.pending(), [refused])
        let before = await fake.log.count
        _ = await drain().drain()
        let after = await fake.log.count
        XCTAssertEqual(before, after)  // refused shares are not retried
    }

    func testProviderRefusalIsTheRetryableOne() async throws {
        // Task 672: the drain reads the detail's code, never the
        // sentence; the sentence here says nothing it could match.
        let payload = try keep("photo", files: 1)
        await fake.failSendOnce(MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":{"code":"provider_refused","error":"No."}}"#))
        let report = await drain().drain()
        XCTAssertEqual(report.refused, [payload.id])
        let refusal = try XCTUnwrap(inbox.drainState(for: payload)?.refusal)
        XCTAssertEqual(refusal.code, .providerRefused)
        XCTAssertTrue(refusal.retryable)
    }

    func testUnavailableCodeRefusesForGood() async throws {
        let payload = try keep("photo", files: 1)
        await fake.failSendOnce(MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":{"code":"unavailable","error":"Gone."}}"#))
        let report = await drain().drain()
        XCTAssertEqual(report.refused, [payload.id])
        let refusal = try XCTUnwrap(inbox.drainState(for: payload)?.refusal)
        XCTAssertEqual(refusal, ShareRefusal(code: .unavailable, retryable: false))
    }

    func testUnsupportedTypeCodeRefusesTheUpload() async throws {
        let payload = try keep("odd", files: 1)
        await fake.failUpload(MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":{"code":"unsupported_type","error":"No."}}"#))
        let report = await drain().drain()
        XCTAssertEqual(report.refused, [payload.id])
        let refusal = try XCTUnwrap(inbox.drainState(for: payload)?.refusal)
        XCTAssertEqual(refusal, ShareRefusal(code: .unsupportedType, retryable: false))
    }

    func testCodelessSend422FromAnOlderEngineStaysRetryable() async throws {
        // An engine older than task 672 sends only its sentence.
        // Whatever the sentence says, the status decides, and a
        // send 422 keeps Try again: the uploads just landed in
        // this chat, so the provider reading is the likely one.
        let payload = try keep("photo", files: 1)
        await fake.failSendOnce(MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":"This attachment is not available."}"#))
        let report = await drain().drain()
        XCTAssertEqual(report.refused, [payload.id])
        let refusal = try XCTUnwrap(inbox.drainState(for: payload)?.refusal)
        XCTAssertEqual(refusal, ShareRefusal(code: .providerRefused, retryable: true))
    }

    func testTransientFailureStopsAndKeepsOrder() async throws {
        let older = try keep("first", files: 1, at: 0)
        let newer = try keep("second", at: 10)
        await fake.failUpload(URLError(.notConnectedToInternet))
        let report = await drain().drain()
        XCTAssertTrue(report.deferred)
        XCTAssertEqual(report.sent, [])
        XCTAssertNil(try inbox.drainState(for: newer))
        XCTAssertNil(try inbox.drainState(for: older)?.refusal)
        XCTAssertEqual(inbox.pending(), [older, newer])
    }

    func testCorruptStateBlocksOnlyThatShare() async throws {
        let corrupt = try keep("stuck", at: 0)
        let newer = try keep("later", at: 10)
        let folder = directory.appending(path: corrupt.id.uuidString, directoryHint: .isDirectory)
        try Data("not json".utf8).write(to: folder.appending(path: "drain.json"))
        let report = await drain().drain()
        XCTAssertEqual(report.blocked, [corrupt.id])
        XCTAssertEqual(report.sent, [newer.id])
        XCTAssertEqual(try Data(contentsOf: folder.appending(path: "drain.json")),
                       Data("not json".utf8))
    }
}

/// Records calls in order; failures scripted per phase.
actor FakeDrainCalls {
    struct Entry: Sendable {
        var kind: String
        var conversationID: String?
        var attachmentID: UUID?
        var messageID: UUID?
        var attachmentIDs: [UUID] = []
        var text: String?
        var statePersisted = false
    }

    private let inbox: ShareInbox
    private(set) var log: [Entry] = []
    private var uploadError: Error?
    private var sendErrors: [Error] = []

    init(inbox: ShareInbox) { self.inbox = inbox }
    func failUpload(_ error: Error) { uploadError = error }
    func failSendOnce(_ error: Error) { sendErrors.append(error) }

    nonisolated var calls: ShareDrainCalls {
        ShareDrainCalls(
            createConversation: { await self.create() },
            upload: { try await self.upload(
                id: $0, conversationID: $1, file: $2, kept: $3) },
            send: { try await self.send(conversationID: $0, text: $1,
                                         messageID: $2, attachmentIDs: $3) })
    }

    private func create() -> String {
        log.append(Entry(kind: "create")); return "c-new"
    }

    private func upload(
        id: UUID, conversationID: String, file: SharedFile, kept: ShareKeptFile
    ) throws {
        // A kept file must exist where the drain says it does; only
        // bytes (a converted image) arrive without a file.
        if case .file(let url) = kept {
            XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
        }
        let persisted = inbox.pending().contains {
            (try? inbox.drainState(for: $0)) != nil
        }
        log.append(Entry(kind: "upload", conversationID: conversationID,
                         attachmentID: id, statePersisted: persisted))
        if let uploadError { throw uploadError }
    }

    private func send(conversationID: String, text: String,
                      messageID: UUID, attachmentIDs: [UUID]) throws {
        log.append(Entry(kind: "send", conversationID: conversationID,
                         messageID: messageID, attachmentIDs: attachmentIDs, text: text))
        if !sendErrors.isEmpty { throw sendErrors.removeFirst() }
    }
}
