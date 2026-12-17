import Foundation
import XCTest
@testable import MaxKit

/// The library model's decoding against the engine's wire shape, and the
/// pure helpers the screens group and split with (task 572).
final class LibraryTests: XCTestCase {

    // MARK: - Decoding

    func testALibraryItemDecodes() throws {
        let items = try JSONDecoder().decode(
            [LibraryEntry].self, from: Data(Self.libraryJSON.utf8)
        )
        XCTAssertEqual(items.count, 2)
        let picture = try XCTUnwrap(items.first)
        XCTAssertEqual(picture.id, "att-1")
        XCTAssertEqual(picture.kind, .media)
        XCTAssertEqual(picture.source, .you)
        XCTAssertEqual(picture.name, "photo.png")
        XCTAssertEqual(picture.contentType, "image/png")
        XCTAssertEqual(picture.size, 1024)
        XCTAssertEqual(picture.createdAt, try isoDate("2026-12-10T07:00:00+00:00"))
        XCTAssertEqual(picture.conversationID, "chat-1")
        XCTAssertEqual(picture.messageID, "msg-1")
        // "Go to chat" (task 914): the target names the chat and
        // the carrying message; an item with no chat has no target
        // and shows no button. An older engine omits message_id,
        // which decodes as nil above for the second item.
        XCTAssertEqual(
            picture.chatTarget,
            LibraryChatTarget(conversationID: "chat-1", messageID: "msg-1")
        )
        let notes = try XCTUnwrap(items.last)
        XCTAssertEqual(notes.kind, .file)
        XCTAssertEqual(notes.source, .max)
        XCTAssertNil(notes.conversationID)
        XCTAssertNil(notes.messageID)
        XCTAssertNil(notes.chatTarget)
        // An older engine lists the chat without the message:
        // the target still opens it, at its end.
        var older = picture
        older.messageID = nil
        XCTAssertEqual(
            older.chatTarget,
            LibraryChatTarget(conversationID: "chat-1", messageID: nil)
        )
    }

    /// A kind a newer engine adds decodes as `.unknown` instead of failing
    /// the whole list, and flags itself as unknown.
    func testAnUnknownLibraryKindDecodesAsUnknown() throws {
        let json = Self.libraryJSON.replacingOccurrences(
            of: "\"media\"", with: "\"hologram\""
        )
        let items = try JSONDecoder().decode([LibraryEntry].self, from: Data(json.utf8))
        let kind = try XCTUnwrap(items.first).kind
        XCTAssertEqual(kind, .unknown("hologram"))
        XCTAssertTrue(kind.isUnknown)
    }

    func testAnUnknownLibrarySourceDecodesAsUnknown() throws {
        let json = Self.libraryJSON.replacingOccurrences(
            of: "\"you\"", with: "\"shared\""
        )
        let items = try JSONDecoder().decode([LibraryEntry].self, from: Data(json.utf8))
        XCTAssertEqual(try XCTUnwrap(items.first).source, .unknown("shared"))
    }

    // MARK: - Day sections

    func testDaySectionsGroupNewestDayFirstAndNewestFirstWithinADay() throws {
        let first = try Self.item(
            id: "a", kind: .file, source: .you, time: "2026-12-11T08:00:00+00:00"
        )
        let second = try Self.item(
            id: "b", kind: .media, source: .you, time: "2026-12-11T09:00:00+00:00"
        )
        let third = try Self.item(
            id: "c", kind: .file, source: .max, time: "2026-12-09T08:00:00+00:00"
        )
        let sections = libraryDaySections([first, third, second], calendar: Self.utcCalendar)
        XCTAssertEqual(sections.count, 2)
        XCTAssertEqual(sections[0].day, try isoDate("2026-12-11T00:00:00+00:00"))
        XCTAssertEqual(sections[0].items.map(\.id), ["b", "a"])
        XCTAssertEqual(sections[1].day, try isoDate("2026-12-09T00:00:00+00:00"))
        XCTAssertEqual(sections[1].items.map(\.id), ["c"])
    }

    // MARK: - Files and media

    /// A kind a newer engine added is not known to be media, so it lands in
    /// Files rather than the media tab claiming it.
    func testSplitLibraryItemsPartitionsFilesAndMediaInOrder() throws {
        let picture = try Self.item(
            id: "a", kind: .media, source: .you, time: "2026-12-11T08:00:00+00:00"
        )
        let notes = try Self.item(
            id: "b", kind: .file, source: .max, time: "2026-12-10T08:00:00+00:00"
        )
        let newKind = try Self.item(
            id: "c", kind: .unknown("hologram"), source: .web, time: "2026-12-09T08:00:00+00:00"
        )
        let split = splitLibraryItems([picture, notes, newKind])
        XCTAssertEqual(split.files.map(\.id), ["b", "c"])
        XCTAssertEqual(split.media.map(\.id), ["a"])
    }

    // MARK: - Source filter

    /// All keeps every source (a web download has no chip yet); Max made
    /// and You sent keep only their own, in the order given (task 863).
    func testLibraryItemsFilterBySource() throws {
        let mine = try Self.item(
            id: "a", kind: .media, source: .you, time: "2026-12-11T08:00:00+00:00"
        )
        let made = try Self.item(
            id: "b", kind: .file, source: .max, time: "2026-12-10T08:00:00+00:00"
        )
        let web = try Self.item(
            id: "c", kind: .file, source: .web, time: "2026-12-09T08:00:00+00:00"
        )
        let items = [mine, made, web]
        XCTAssertEqual(libraryItems(items, filter: .all).map(\.id), ["a", "b", "c"])
        XCTAssertEqual(libraryItems(items, filter: .max).map(\.id), ["b"])
        XCTAssertEqual(libraryItems(items, filter: .you).map(\.id), ["a"])
    }

    // MARK: - Detail mapping

    /// The detail maps the wire content type onto the attachment
    /// kind the viewers and safe names speak; anything unpreviewed
    /// stays unknown so it travels as opaque data.
    func testAttachmentKindMapsFromContentType() throws {
        func kind(_ contentType: String) throws -> AttachmentKind {
            try Self.item(
                id: "a", kind: .media, source: .you,
                time: "2026-12-11T08:00:00+00:00", contentType: contentType
            ).attachmentKind
        }
        XCTAssertEqual(try kind("image/png"), .image)
        XCTAssertEqual(try kind("video/mp4"), .video)
        XCTAssertEqual(try kind("application/pdf"), .pdf)
        XCTAssertEqual(try kind("text/plain"), .text)
        XCTAssertEqual(try kind("application/zip"), .unknown("application/zip"))
    }

    // MARK: - Paging cap

    /// The window grows by a page but never past the engine's
    /// 200-item cap, and stops at the cap instead of asking for a
    /// limit the engine refuses with a 422 (dot's audit of #1007).
    func testLibraryNextLimitCapsAtTheEngineMaximum() {
        XCTAssertEqual(libraryNextLimit(currentCount: 50, pageLimit: 50, maxLimit: 200), 100)
        XCTAssertEqual(libraryNextLimit(currentCount: 180, pageLimit: 50, maxLimit: 200), 200)
        XCTAssertEqual(libraryNextLimit(currentCount: 199, pageLimit: 50, maxLimit: 200), 200)
        XCTAssertNil(libraryNextLimit(currentCount: 200, pageLimit: 50, maxLimit: 200))
    }

    // MARK: - Fixtures and helpers

    private static func item(
        id: String, kind: LibraryKind, source: LibrarySource, time: String,
        contentType: String = "application/octet-stream"
    ) throws -> LibraryEntry {
        LibraryEntry(
            id: id, kind: kind, source: source, name: "\(id).bin",
            contentType: contentType, size: 1,
            createdAt: try isoDate(time), conversationID: nil
        )
    }

    private static var utcCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
        return calendar
    }

    /// Two items as the engine answers them: the owner's picture and a
    /// text file Max wrote, the second without a conversation.
    private static let libraryJSON = """
        [{"id":"att-1","kind":"media","source":"you","name":"photo.png",\
        "content_type":"image/png","size":1024,"created_at":"2026-12-10T07:00:00+00:00",\
        "conversation_id":"chat-1","message_id":"msg-1"},\
        {"id":"att-2","kind":"file","source":"max","name":"notes.txt",\
        "content_type":"text/plain","size":7,"created_at":"2026-12-09T07:00:00+00:00",\
        "conversation_id":null}]
        """
}
