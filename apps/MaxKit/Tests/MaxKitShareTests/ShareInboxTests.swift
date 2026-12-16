import Foundation
import XCTest
@testable import MaxKitShare
final class ShareInboxTests: XCTestCase {
    private var directory: URL!
    private var inbox: ShareInbox!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appending(path: "share-inbox-\(UUID().uuidString)", directoryHint: .isDirectory)
        inbox = ShareInbox(directory: directory)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    func testKeepPendingRemoveRoundTrip() throws {
        let file = SharedFile(name: "notes.pdf", contentType: "application/pdf", storedName: "0-notes.pdf")
        let payload = SharePayload(
            createdAt: Date(timeIntervalSince1970: 10),
            target: .currentChat,
            note: "Read this",
            texts: ["quoted"],
            urls: ["https://example.com/a"],
            files: [file]
        )
        try inbox.keep(payload, fileData: [Data("pdf".utf8)])
        XCTAssertEqual(inbox.pending(), [payload])
        XCTAssertEqual(try inbox.data(for: file, in: payload), Data("pdf".utf8))
        XCTAssertEqual(
            payload.messageText,
            "Read this\n\nquoted\n\nhttps://example.com/a"
        )
        inbox.remove(payload)
        XCTAssertEqual(inbox.pending(), [])
    }

    /// Task 673: unpairing and the owner erase clear the whole
    /// inbox — payloads, files, drain state and unfinished
    /// writes — and the next share kept recreates it.
    func testClearDropsEveryShareAndTheNextKeepRecreatesTheInbox() throws {
        let file = SharedFile(name: "a.pdf", contentType: "application/pdf",
                              storedName: "0-a.pdf")
        let kept = SharePayload(target: .newChat, note: "", texts: ["hi"],
                                urls: [], files: [file])
        try inbox.keep(kept, fileData: [Data("x".utf8)])
        var state = ShareDrainState(payload: kept, conversationID: "c-1")
        state.refusal = ShareRefusal(code: .tooLarge, retryable: false)
        try inbox.saveDrainState(state, for: kept)
        try FileManager.default.createDirectory(
            at: directory.appending(path: "unfinished", directoryHint: .isDirectory),
            withIntermediateDirectories: true)
        inbox.clear()
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertFalse(FileManager.default.fileExists(atPath: directory.path))
        // A fixed date: `Date()` does not survive the
        // seconds-since-1970 encoding bit for bit.
        let next = SharePayload(createdAt: Date(timeIntervalSince1970: 20),
                                target: .newChat, note: "", texts: ["next"],
                                urls: [], files: [])
        try inbox.keep(next, fileData: [])
        XCTAssertEqual(inbox.pending(), [next])
    }

    func testKeepCopiesAFileSourceAndHandsBackItsURL() throws {
        let source = directory.appending(path: "clip.mov")
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true)
        try Data("movie".utf8).write(to: source)
        let file = SharedFile(
            name: "clip.mov", contentType: "video/quicktime", storedName: "0-clip.mov")
        // A fixed date, as the other round-trip tests use: `Date()` does
        // not survive the seconds-since-1970 encoding bit for bit.
        let payload = SharePayload(
            createdAt: Date(timeIntervalSince1970: 10),
            target: .newChat, note: "", texts: [], urls: [], files: [file])
        try inbox.keep(payload, files: [.file(source)])
        XCTAssertEqual(inbox.pending(), [payload])
        let kept = try inbox.fileURL(for: file, in: payload)
        XCTAssertEqual(try Data(contentsOf: kept), Data("movie".utf8))
        // The copy stands on its own once the source is gone.
        try FileManager.default.removeItem(at: source)
        XCTAssertEqual(try inbox.data(for: file, in: payload), Data("movie".utf8))
    }

    func testPendingIsOldestFirstAndSkipsUnfinishedWrites() throws {
        let newer = SharePayload(
            createdAt: Date(timeIntervalSince1970: 20),
            target: .newChat, note: "", texts: ["newer"], urls: [], files: []
        )
        let older = SharePayload(
            createdAt: Date(timeIntervalSince1970: 10),
            target: .newChat, note: "", texts: ["older"], urls: [], files: []
        )
        try inbox.keep(newer, fileData: [])
        try inbox.keep(older, fileData: [])
        // A folder whose payload never landed is not a share to send.
        try FileManager.default.createDirectory(
            at: directory.appending(path: UUID().uuidString, directoryHint: .isDirectory),
            withIntermediateDirectories: true
        )
        XCTAssertEqual(inbox.pending().map(\.id), [older.id, newer.id])
    }

    func testFileOnlyShareHasNoTextButIsNotEmpty() {
        let payload = SharePayload(
            target: .newChat, note: "  ", texts: [], urls: [],
            files: [SharedFile(name: "a.png", contentType: "image/png", storedName: "0-a.png")]
        )
        XCTAssertEqual(payload.messageText, "")
        XCTAssertFalse(payload.isEmpty)
        XCTAssertTrue(
            SharePayload(target: .newChat, note: "", texts: [], urls: [], files: []).isEmpty
        )
    }

    func testKeepRefusesUnsafeStoredNames() {
        for name in ["../escape", "payload.json", ""] {
            let payload = SharePayload(
                target: .newChat, note: "", texts: [], urls: [],
                files: [SharedFile(name: "a", contentType: "text/plain", storedName: name)]
            )
            XCTAssertThrowsError(try inbox.keep(payload, fileData: [Data()]))
        }
        XCTAssertEqual(inbox.pending(), [])
    }

    func testFractionalCreatedAtRoundTrips() throws {
        let payload = SharePayload(
            createdAt: Date(timeIntervalSince1970: 10.25),
            target: .newChat, note: "", texts: ["x"], urls: [], files: []
        )
        try inbox.keep(payload, fileData: [])
        XCTAssertEqual(inbox.pending(), [payload])
    }

    func testKeepRefusesMismatchedFileData() {
        let payload = SharePayload(
            target: .newChat, note: "", texts: ["x"], urls: [],
            files: [SharedFile(name: "a.png", contentType: "image/png", storedName: "0-a.png")]
        )
        XCTAssertThrowsError(try inbox.keep(payload, fileData: []))
        XCTAssertEqual(inbox.pending(), [])
    }
}
