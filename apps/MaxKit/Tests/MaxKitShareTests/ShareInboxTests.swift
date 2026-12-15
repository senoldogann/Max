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
