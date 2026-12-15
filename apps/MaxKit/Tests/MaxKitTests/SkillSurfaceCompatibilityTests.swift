import Foundation
@testable import MaxKit
import XCTest

final class SkillSurfaceCompatibilityTests: XCTestCase {
    func testMissingSkillFlagKeepsExistingSettingsCatalog() {
        let baseline = SettingsCatalog.groups.flatMap { $0 }.map(\.id)
        XCTAssertEqual(SettingsCatalog.groups(supportsSkills: false).flatMap { $0 }.map(\.id), baseline)
        let enabled = SettingsCatalog.groups(supportsSkills: true).flatMap { $0 }.map(\.id)
        XCTAssertEqual(enabled, baseline + ["Skills"])
    }

    func testPendingSkillReferenceMapsToOnlyItsOwnerMessage() throws {
        for role in ["user", "assistant"] {
            let data = Data("""
            {
              "id": "62952da0db234834a283c2b54b8014c3",
              "conversation_id": "chat",
              "role": "\(role)", "text": "Remember the format.",
              "created_at": "2026-12-13T23:00:00Z",
              "skill_proposal": {"proposal_id":"fad5aac9fdc44ea19477b09b895a2a82"}
            }
            """.utf8)
            let message = try JSONDecoder().decode(MessageOut.self, from: data)
            let mapped = try chatMessage(from: message)
            XCTAssertEqual(
                mapped.skillProposalID,
                role == "user" ? "fad5aac9fdc44ea19477b09b895a2a82" : nil
            )
            // Only the engine's next authenticated transcript should restore the review tile.
            XCTAssertNil(messageOut(from: mapped, conversationID: "chat").skillProposal)
        }
    }

    func testScheduledEventKeepsItsKindWithoutAnOwnerSkillCard() throws {
        let data = Data("""
        {
          "id": "62952da0db234834a283c2b54b8014c3",
          "conversation_id": "chat",
          "role": "user", "text": "Scheduled turn",
          "created_at": "2026-12-13T23:00:00Z",
          "kind": "scheduled_event",
          "skill_proposal": {"proposal_id":"fad5aac9fdc44ea19477b09b895a2a82"}
        }
        """.utf8)
        let message = try JSONDecoder().decode(MessageOut.self, from: data)
        XCTAssertEqual(message.kind, .scheduledEvent)
        XCTAssertNotNil(message.skillProposal)
        let mapped = try chatMessage(from: message)
        XCTAssertTrue(mapped.isScheduledEvent)
        XCTAssertNil(mapped.skillProposalID)
    }

}
