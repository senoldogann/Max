import Foundation
import XCTest
@testable import MaxKitCore

/// Task 711: the approved one-row mockup must follow actual run events,
/// not a timer, tentative text, or private tool arguments.
final class ChatRunProgressTests: XCTestCase {
    func testTextAndAnswerOnlyToolsDoNotStartARow() {
        let events: [RunEvent] = [
            .started, .textDelta("Quick answer"), .usage(inputTokens: 1, outputTokens: 2),
            .toolCall(id: "question", name: "mcp__max__ask_owner", argumentsJSON: nil),
            .toolCall(id: "card", name: "mcp__max__present_items", argumentsJSON: nil),
            .toolCall(id: "unknown", name: "mcp__other__browser_navigate", argumentsJSON: nil),
            .done
        ]
        let rowKinds = events.reduce(into: (ChatRunProgress(), [ChatProgressKind?]())) {
            $0.0 = $0.0.applying($1)
            $0.1.append($0.0.kind)
        }.1
        XCTAssertTrue(rowKinds.allSatisfy { $0 == nil })
    }

    func testBrowserWorkUpdatesTheKindWithoutRepeatingItForEveryEvent() throws {
        let open = ChatRunProgress().applying(
            .toolCall(id: "a", name: "mcp__max__browser_navigate", argumentsJSON: "private input")
        )
        XCTAssertEqual(open.kind, .openingPage)
        XCTAssertEqual(open, open.applying(.textDelta("Acknowledgement")))
        let repeated = open.applying(try step(kind: "page_open", outcome: "ok"))
        XCTAssertEqual(repeated, open)
        let next = repeated.applying(try step(kind: "page_read", outcome: "ok"))
        XCTAssertEqual(next.kind, .readingPage)
        XCTAssertEqual(next.applying(.done).kind, .finished)
    }

    func testPendingApprovalWinsUntilItsMatchingDecision() throws {
        let started = ChatRunProgress().applying(approval("a"))
        let second = started.applying(approval("b"))
        let step = try step(kind: "web_search", outcome: "ok")
        let working = second.applying(step)
        XCTAssertEqual(started.kind, .waitingForApproval)
        XCTAssertEqual(working.kind, started.kind)
        XCTAssertEqual(working.applying(.approvalResolved(id: "other", status: .allowed)), working)
        let waiting = working.applying(.approvalResolved(id: "a", status: .allowed))
        XCTAssertEqual(waiting.kind, .waitingForApproval)
        XCTAssertEqual(waiting.applying(.approvalResolved(id: "b", status: .allowed)).kind, .searching)
    }

    func testSecretAndApprovalIDsDoNotResolveEachOther() {
        let mixed = ChatRunProgress().applying(approval("same")).applying(
            .secretRequested(SecretRequestedEvent(
                id: "same", label: "Private label", reason: "Private reason",
                site: "private.invalid", kind: SecretKind(rawValue: "password")
            ))
        )
        XCTAssertEqual(mixed.kind, .waitingForApproval)
        let secret = mixed.applying(.approvalResolved(id: "same", status: .allowed))
        XCTAssertEqual(secret.kind, .waitingForSecret)
        XCTAssertEqual(
            secret.applying(.secretResolved(id: "same", status: .saved, entryRef: "opaque")).kind,
            .ownerResponded
        )
    }

    func testHelpRequestWaitsUntilItsMatchingResolution() {
        let waiting = ChatRunProgress().applying(
            .helpRequested(HelpRequestedEvent(id: "h", kind: HelpKind(rawValue: "login")))
        )
        XCTAssertEqual(waiting.kind, .waitingForHelp)
        XCTAssertEqual(waiting.applying(.helpResolved(id: "other", status: .continued)), waiting)
        XCTAssertEqual(waiting.applying(.helpResolved(id: "h", status: .pending)), waiting)
        XCTAssertEqual(waiting.applying(.helpResolved(id: "h", status: .continued)).kind, .ownerResponded)
        XCTAssertEqual(waiting.applying(.helpResolved(id: "h", status: .stopped)).kind, .stepRefused)
        XCTAssertEqual(waiting.applying(.done).kind, .finished)
    }

    func testAnApprovalSummaryStepAloneDoesNotPretendARequestIsPending() throws {
        let progress = ChatRunProgress()
        XCTAssertEqual(progress.applying(try step(kind: "approval_ask", outcome: "ok")), progress)
        XCTAssertEqual(progress.applying(try step(kind: "future-kind", outcome: "ok")), progress)
        XCTAssertEqual(progress.applying(try step(kind: "page_read", outcome: "ok", agent: 2)), progress)
    }

    func testRefusalAndStopAreNotReportedAsSuccess() throws {
        let refused = ChatRunProgress().applying(.stepRefused(StepRefusedEvent(
            tool: "private name", refusal: StepRefusal(reason: .blockedByPolicy)
        )))
        XCTAssertEqual(refused.kind, .stepRefused)
        let failed = refused.applying(try step(kind: "page_read", outcome: "failed"))
        XCTAssertEqual(failed.kind, .stepFailed)
        let stopped = failed.applying(.error(code: .interrupted, message: "private text", detail: nil))
        XCTAssertEqual(stopped.kind, .stopped)
        XCTAssertEqual(stopped.applying(approval("late")), stopped)
        XCTAssertEqual(stopped.applying(.started), stopped)
        XCTAssertEqual(stopped.applying(.done), stopped)
    }

    private func approval(_ id: String) -> RunEvent {
        .approvalRequested(ApprovalRequestedEvent(
            id: id, category: ApprovalCategory(rawValue: "browser"), categories: [],
            summary: "Private text"
        ))
    }

    private func step(kind: String, outcome: String, agent: Int = 0) throws -> RunEvent {
        try JSONDecoder().decode(RunEvent.self, from: Data("""
            {"type":"tool_step","call_id":"opaque","agent":\(agent),"depth":0,"kind":"\(kind)",
             "tool":"private-tool","target":"private-target","outcome":"\(outcome)","counts":{},
             "started_at":"2026-12-15T00:00:00Z"}
            """.utf8))
    }
}
