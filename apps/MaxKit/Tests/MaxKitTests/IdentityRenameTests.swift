import Foundation
import XCTest
@testable import MaxKit

/// Found by the review of PR #423 (finding 3): a rename from the profile that met
/// a 409, 413, 422 or no connection said nothing, the name silently stayed the
/// old one, and after a conflict every later rename did nothing while the
/// pencil stayed enabled. These cover the decisions both apps now share.
final class IdentityRenameTests: XCTestCase {

    func testStatusesSortIntoOutcomes() {
        XCTAssertEqual(memorySaveOutcome(for: MaxClientError.http(statusCode: 409, body: "")), .conflict)
        XCTAssertEqual(memorySaveOutcome(for: MaxClientError.http(statusCode: 413, body: "")), .tooLarge)
        XCTAssertEqual(memorySaveOutcome(for: MaxClientError.http(statusCode: 422, body: "")), .rejected)
        XCTAssertEqual(memorySaveOutcome(for: MaxClientError.http(statusCode: 500, body: "")), .failed)
        XCTAssertEqual(
            memorySaveOutcome(for: MaxClientError.http(statusCode: 503, body: "")),
            .unreachable(.macNotAnswering)
        )
    }

    func testOfflineAndTimeoutAreUnreachable() {
        XCTAssertEqual(
            memorySaveOutcome(for: URLError(.notConnectedToInternet)), .unreachable(.deviceOffline)
        )
        XCTAssertEqual(memorySaveOutcome(for: URLError(.timedOut)), .unreachable(.timedOut))
        XCTAssertEqual(
            memorySaveOutcome(for: URLError(.cannotFindHost)), .unreachable(.tailnetUnreachable)
        )
        XCTAssertEqual(memorySaveOutcome(for: MaxClientError.deviceTokenRejected), .failed)
    }

    func testAConflictIsRetriedOnceOnTheReloadedFile() {
        XCTAssertEqual(identityRenameStep(after: .conflict, retried: false), .reloadAndRetry)
        XCTAssertEqual(identityRenameStep(after: .conflict, retried: true), .finish)
        let others: [MemorySaveOutcome] = [
            .saved, .tooLarge, .rejected, .unreachable(.deviceOffline), .failed, .notSent,
        ]
        for outcome in others {
            XCTAssertEqual(identityRenameStep(after: outcome, retried: false), .finish, "\(outcome)")
        }
    }

    func testEveryFailedRenameSaysSomething() {
        let failures: [MemorySaveOutcome] = [
            .conflict, .tooLarge, .rejected, .unreachable(.deviceOffline), .failed,
        ]
        for outcome in failures {
            XCTAssertNotNil(identityRenameNotice(outcome), "\(outcome)")
        }
        XCTAssertNil(identityRenameNotice(.saved))
        XCTAssertNil(identityRenameNotice(.notSent))
    }

    func testRenameNoticesNameTheirCause() {
        let conflict = identityRenameNotice(.conflict)
        let tooLarge = identityRenameNotice(.tooLarge)
        let failed = identityRenameNotice(.failed)
        XCTAssertEqual(Set([conflict, tooLarge, failed]).count, 3)
        XCTAssertEqual(identityRenameNotice(.rejected), failed)
        // Offline carries the same reason the rest of the app gives for it.
        let offline = identityRenameNotice(.unreachable(.deviceOffline)) ?? ""
        XCTAssertTrue(offline.contains(ownerFacingText(for: .deviceOffline)))
        let notAnswering = identityRenameNotice(.unreachable(.macNotAnswering)) ?? ""
        XCTAssertTrue(notAnswering.contains(ownerFacingText(for: .macNotAnswering)))
        // A rename keeps no draft, so it never borrows the editor's wording.
        for outcome: MemorySaveOutcome in [.conflict, .tooLarge, .failed, .unreachable(.deviceOffline)] {
            XCTAssertNotEqual(identityRenameNotice(outcome), memorySaveIssue(outcome, file: .identity))
        }
    }

    func testTheEditorKeepsItsMessages() {
        XCTAssertNil(memorySaveIssue(.saved, file: .identity))
        XCTAssertNil(memorySaveIssue(.notSent, file: .soul))
        XCTAssertNotEqual(
            memorySaveIssue(.tooLarge, file: .identity), memorySaveIssue(.tooLarge, file: .memory)
        )
        XCTAssertNotEqual(
            memorySaveIssue(.rejected, file: .identity), memorySaveIssue(.rejected, file: .soul)
        )
        XCTAssertEqual(
            memorySaveIssue(.rejected, file: .memory), memorySaveIssue(.failed, file: .memory)
        )
        XCTAssertEqual(
            memorySaveIssue(.unreachable(.deviceOffline), file: .soul),
            memorySaveIssue(.failed, file: .soul)
        )
    }

    func testThePencilIsOffWhileAConflictIsUnresolved() {
        XCTAssertTrue(
            identityRenameEnabled(
                hasDocument: true, working: false, editing: false, conflict: false, unsupported: false
            )
        )
        XCTAssertFalse(
            identityRenameEnabled(
                hasDocument: true, working: false, editing: false, conflict: true, unsupported: false
            )
        )
        XCTAssertFalse(
            identityRenameEnabled(
                hasDocument: false, working: false, editing: false, conflict: false, unsupported: false
            )
        )
        XCTAssertFalse(
            identityRenameEnabled(
                hasDocument: true, working: true, editing: false, conflict: false, unsupported: false
            )
        )
        // A rename would replace the draft open in the editor.
        XCTAssertFalse(
            identityRenameEnabled(
                hasDocument: true, working: false, editing: true, conflict: false, unsupported: false
            )
        )
        XCTAssertFalse(
            identityRenameEnabled(
                hasDocument: true, working: false, editing: false, conflict: false, unsupported: true
            )
        )
    }

    func testReloadIsOfferedForAConflictOutsideTheEditor() {
        XCTAssertTrue(identityRenameOffersReload(conflict: true, editing: false))
        XCTAssertFalse(identityRenameOffersReload(conflict: true, editing: true))
        XCTAssertFalse(identityRenameOffersReload(conflict: false, editing: false))
    }

    func testTheNoticeShowsUnderALoadedNameOnly() {
        XCTAssertEqual(identityNameNotice(issue: "why", hasDocument: true, editing: false), "why")
        XCTAssertNil(identityNameNotice(issue: "why", hasDocument: false, editing: false))
        XCTAssertNil(identityNameNotice(issue: "why", hasDocument: true, editing: true))
        XCTAssertNil(identityNameNotice(issue: nil, hasDocument: true, editing: false))
    }
}
