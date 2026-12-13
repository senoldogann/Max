import Foundation
import XCTest
@testable import MaxKit

/// The pending-message journal across builds. Found in review round 3 of
/// PR 325 (task 363): a recovered entry was written with a phase an older
/// build cannot decode, so that build failed to load the whole journal and
/// refused every send until the owner upgraded again.
@MainActor
final class PendingChatJournalCompatibilityTests: DeletedChatTestCase {

    /// A recovered entry, written as leaving a deleted chat writes it,
    /// decodes in the stable build, as an entry under review it never posts.
    func testARecoveredEntryDecodesInTheStableBuildAsUnderReview() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let journal = try await addUnsentMessages(["kept"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)

        let files = try FileManager.default.contentsOfDirectory(at: journal.directory, includingPropertiesForKeys: nil)
        let decoded = try files.map { try JSONDecoder().decode(StableBuildPendingChatSend.self, from: Data(contentsOf: $0)) }

        XCTAssertEqual(decoded.map(\.phase), [.review])
        XCTAssertEqual(decoded.map(\.text), ["kept"])
    }

    /// An entry the stable build wrote has no recovered key: this build
    /// reads it as an ordinary entry under review, not as recovered text.
    func testAnEntryWithoutTheRecoveredKeyIsNotRecovered() throws {
        let stable = StableBuildPendingChatSend(
            id: UUID(), conversationID: "A", text: "old", date: Date(timeIntervalSince1970: 1_800_000_000),
            spokenLanguage: nil, dictated: false, phase: .review
        )

        let decoded = try JSONDecoder().decode(PendingChatSend.self, from: JSONEncoder().encode(stable))

        XCTAssertEqual(decoded.phase, .review)
        XCTAssertNil(decoded.recoveredFromDeletedChat)
        XCTAssertFalse(decoded.isRecovered)
    }
}

/// `PendingChatSend` as the stable build has it: a copy of
/// apps/MaxKit/Sources/MaxKit/Chat/PendingChatStore.swift at tag
/// stable-20261211 (98f149b9), the build an owner goes back to.
private struct StableBuildPendingChatSend: Codable, Equatable {
    enum Phase: String, Codable {
        case waiting
        case postedWithID
        case review
    }

    let id: UUID
    let conversationID: String
    let text: String
    let date: Date
    let spokenLanguage: String?
    let dictated: Bool
    var phase: Phase = .waiting
}
