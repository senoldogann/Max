import Foundation
import XCTest
@testable import MaxKit

/// Task 236: the owner composer identifies one explicit leading slash
/// without treating arbitrary prose, code or voice as a skill invocation.
final class SkillSlashDraftTests: XCTestCase {
    func testPickerIsBoundedButTypingCanFindLaterSkills() {
        let catalog = (10...20).map {
            SkillSummary(id: String($0), slug: "notes-\($0)", revision: 1, title: nil)
        }

        XCTAssertEqual(skillPickerMatches(catalog, prefix: "notes").map(\.slug),
                       (10...17).map { "notes-\($0)" })
        XCTAssertEqual(skillPickerMatches(catalog, prefix: "notes-20").map(\.slug), ["notes-20"])
    }

    func testBareSlashAndASCIIPrefixFilterWithoutBeingRunnable() {
        let cases = [("/", ""), ("/s", "s"), ("/skill-", "skill-")]
        for (text, prefix) in cases {
            XCTAssertEqual(SkillSlashDraft(text).pickerPrefix, prefix)
            XCTAssertNil(SkillSlashDraft(text).runnableSlug)
        }
    }

    func testExactWithArgumentsAndConsecutiveInternalHyphens() {
        let draft = SkillSlashDraft("/save--notes  first line\nsecond line  ")
        XCTAssertEqual(draft.runnableSlug, "save--notes")
        XCTAssertEqual(draft.arguments, "first line\nsecond line")
        XCTAssertNil(draft.pickerPrefix)
        XCTAssertEqual(SkillSlashDraft("/short").pickerPrefix, "short")
        XCTAssertEqual(SkillSlashDraft("/short").runnableSlug, "short")
    }

    func testNoInvocationInsideProseOrCodeOrAfterWhitespaceOrBOM() {
        for text in ["before /hello", "`/hello`", "```\n/hello\n```"] {
            XCTAssertEqual(SkillSlashDraft(text), .plain)
        }
        for text in [" /hello", "\u{FEFF}/hello", "//comment", "/\u{0301}skill", "/go/path", "/naïve", "/MIx", "/-name"] {
            XCTAssertEqual(SkillSlashDraft(text), .invalid)
        }
    }

    func testTypedAndLiteralRequestsUseDistinctFailClosedRoutes() {
        let invocation = PendingSkillInvocation(skillID: "original", revision: 3, arguments: "remaining text")
        let typed = post(slash: .skill(invocation))
        let literal = post(slash: .literal)
        for queueSupported in [true, false] {
            XCTAssertEqual(
                pendingChatRoute(typed, held: [], queueSupported: queueSupported, skillsSupported: true),
                .skill(invocation)
            )
            XCTAssertEqual(
                pendingChatRoute(literal, held: [], queueSupported: queueSupported, skillsSupported: true),
                .literal
            )
            for supported: Bool? in [nil, false] {
                XCTAssertNil(pendingChatRoute(typed, held: [], queueSupported: queueSupported, skillsSupported: supported))
                XCTAssertNil(pendingChatRoute(literal, held: [], queueSupported: queueSupported, skillsSupported: supported))
            }
        }
        var held = typed
        held.phase = .review
        XCTAssertNil(pendingChatRoute(held, held: [], queueSupported: true, skillsSupported: true))
        XCTAssertNil(pendingChatRoute(typed, held: [typed.id], queueSupported: true, skillsSupported: true))
    }

    func testTypedJournalSurvivesRestartAndOldAppCannotFindTheEntryAsText() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = PendingChatStore(directory: directory)
        let invocation = PendingSkillInvocation(skillID: "original", revision: 3, arguments: "remaining text")
        var typed = post(slash: .skill(invocation))
        typed.phase = .postedWithID
        try store.save(typed)
        let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        XCTAssertEqual(files.count, 1)
        XCTAssertNil(UUID(uuidString: try XCTUnwrap(files.first).deletingPathExtension().lastPathComponent))
        let restored = try XCTUnwrap(try PendingChatStore(directory: directory).load().first)
        XCTAssertEqual(restored, typed)
        XCTAssertEqual(pendingChatRoute(restored, held: [], queueSupported: false, skillsSupported: true), .skill(invocation))
        XCTAssertNil(pendingChatRoute(restored, held: [], queueSupported: true, skillsSupported: false))
        try store.acknowledge(restored.id)
        XCTAssertTrue(try store.load().isEmpty)
    }

    func testReplayUsesWireIdentityNotTheVisibleSlashSpacing() {
        let pinned = PendingSkillInvocation(skillID: "original", revision: 3, arguments: "remaining text")
        let updated = PendingSkillInvocation(skillID: "original", revision: 4, arguments: "remaining text")
        let pending = post(slash: .skill(pinned))
        XCTAssertTrue(pending.repeats(conversationID: pending.conversationID, text: "/saved    remaining text", slash: .skill(pinned)))
        XCTAssertFalse(pending.repeats(conversationID: pending.conversationID, text: pending.text, slash: .skill(updated)))
        XCTAssertFalse(pending.repeats(conversationID: pending.conversationID, text: pending.text, slash: .literal))
    }

    func testPreUpgradeRawSlashJournalCannotBypassExplicitChoice() {
        let legacy = post(slash: nil)
        for supportsSkills in [true, false] {
            XCTAssertNil(
                pendingChatRoute(legacy, held: [], queueSupported: true, skillsSupported: supportsSkills)
            )
        }
    }

    private func post(slash: PendingSlashSend?) -> PendingChatSend {
        PendingChatSend(
            id: UUID(), conversationID: "owner-chat", text: "/saved remaining text", date: .now,
            spokenLanguage: nil, dictated: false, slash: slash
        )
    }
}
