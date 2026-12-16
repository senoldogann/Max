import Foundation
import XCTest
@testable import MaxKit

/// The recent-changes model's decoding against the engine's wire shape
/// (task 545): actor and op decode tolerantly, a forgotten row carries
/// no text, and the page cursor round-trips.
final class MemoryChangesTests: XCTestCase {

    func testAPageDecodes() throws {
        let page = try JSONDecoder().decode(
            MemoryChangesPage.self, from: Data(Self.pageJSON.utf8)
        )
        XCTAssertEqual(page.changes.count, 3)
        XCTAssertEqual(page.nextBefore, 7)

        let update = try XCTUnwrap(page.changes.first)
        XCTAssertEqual(update.id, 9)
        XCTAssertEqual(update.actor, .reflection)
        XCTAssertEqual(update.op, .update)
        XCTAssertEqual(update.section, "People")
        XCTAssertNil(update.sectionBefore)
        XCTAssertEqual(update.beforeText, "Ayşe: sister, lives in İzmir.")
        XCTAssertEqual(update.afterText, "Ayşe: sister, lives in Ankara.")
        XCTAssertEqual(update.source, "said")
        XCTAssertNil(update.reason)
        XCTAssertEqual(update.createdAt, try isoDate("2026-12-15T12:00:00+00:00"))
        XCTAssertFalse(update.isForget)

        let forget = page.changes[1]
        XCTAssertEqual(forget.op, .remove)
        XCTAssertTrue(forget.isForget)
        XCTAssertNil(forget.beforeText)
        XCTAssertNil(forget.afterText)

        let save = try XCTUnwrap(page.changes.last)
        XCTAssertEqual(save.actor, .owner)
        XCTAssertEqual(save.op, .ownerSave)
        XCTAssertNil(save.section)
        XCTAssertNil(save.beforeText)
    }

    /// An actor or op a newer engine adds decodes as `.unknown` instead
    /// of failing the whole page, and flags itself as unknown.
    func testUnknownActorAndOpDecodeAsUnknown() throws {
        let json =
            Self.pageJSON
            .replacingOccurrences(of: "\"reflection\"", with: "\"consolidation\"")
            .replacingOccurrences(of: "\"update\"", with: "\"rewrite\"")
        let page = try JSONDecoder().decode(MemoryChangesPage.self, from: Data(json.utf8))
        let row = try XCTUnwrap(page.changes.first)
        XCTAssertEqual(row.actor, .unknown("consolidation"))
        XCTAssertTrue(row.actor.isUnknown)
        XCTAssertEqual(row.op, .unknown("rewrite"))
        XCTAssertTrue(row.op.isUnknown)
    }

    func testTheLastPageHasNoCursor() throws {
        let json = Self.pageJSON.replacingOccurrences(
            of: "\"next_before\": 7", with: "\"next_before\": null"
        )
        let page = try JSONDecoder().decode(MemoryChangesPage.self, from: Data(json.utf8))
        XCTAssertNil(page.nextBefore)
    }

    // MARK: - Row text

    func testRowTextNamesAForgetWithoutText() throws {
        let page = try JSONDecoder().decode(
            MemoryChangesPage.self, from: Data(Self.pageJSON.utf8)
        )
        let forget = page.changes[1]
        XCTAssertEqual(memoryChangeTitle(for: forget, locale: Locale(identifier: "en")), "Forgot one entry")
        XCTAssertNil(memoryChangeDetail(for: forget))

        let update = try XCTUnwrap(page.changes.first)
        XCTAssertEqual(memoryChangeTitle(for: update, locale: Locale(identifier: "en")), "Ayşe: sister, lives in Ankara.")
        XCTAssertEqual(memoryChangeDetail(for: update), "Ayşe: sister, lives in İzmir.")
        let caption = memoryChangeCaption(
            for: update,
            now: try isoDate("2026-12-15T12:30:00+00:00"),
            calendar: Calendar(identifier: .gregorian),
            locale: Locale(identifier: "en")
        )
        XCTAssertTrue(caption.hasPrefix("Updated · People · "), caption)

        let save = try XCTUnwrap(page.changes.last)
        XCTAssertEqual(memoryChangeTitle(for: save, locale: Locale(identifier: "en")), "You edited memory")
        XCTAssertEqual(
            memoryChangeTitle(for: forget, locale: Locale(identifier: "tr")), "Bir kayıt unutuldu"
        )
    }

    private static let pageJSON = """
        {
          "changes": [
            {
              "id": 9,
              "actor": "reflection",
              "op": "update",
              "section": "People",
              "section_before": null,
              "before_text": "Ayşe: sister, lives in İzmir.",
              "after_text": "Ayşe: sister, lives in Ankara.",
              "source": "said",
              "reason": null,
              "created_at": "2026-12-15T12:00:00+00:00"
            },
            {
              "id": 8,
              "actor": "chat",
              "op": "remove",
              "section": "People",
              "section_before": null,
              "before_text": null,
              "after_text": null,
              "source": null,
              "reason": "forget",
              "created_at": "2026-12-15T11:00:00+00:00"
            },
            {
              "id": 7,
              "actor": "owner",
              "op": "owner_save",
              "section": null,
              "section_before": null,
              "before_text": null,
              "after_text": null,
              "source": null,
              "reason": null,
              "created_at": "2026-12-15T10:00:00+00:00"
            }
          ],
          "next_before": 7
        }
        """
}
