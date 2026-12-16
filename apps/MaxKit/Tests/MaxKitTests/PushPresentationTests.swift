import XCTest
@testable import MaxKit

/// Task 884: while the owner is in the app, no notification banners
/// or sounds, whatever its kind; in the background nothing changes.
/// One row per kind, in the foreground and in the background, so a
/// new kind cannot slip in without its row being decided here too.
final class PushPresentationTests: XCTestCase {

    private struct Row {
        let kind: PushKind?
        let foreground: PushPresentation
    }

    private var rows: [Row] {
        [
            // The kinds that need the owner's answer are quiet in the
            // app too: their card is already on screen there. They
            // still banner in the background (checked below).
            Row(
                kind: .approval(id: "appr_1", summary: nil, titleKey: nil),
                foreground: .quiet
            ),
            Row(kind: .secretRequest(conversationID: "c7"), foreground: .quiet),
            Row(
                kind: .ownerHelp(conversationID: "c7", runID: "r1"),
                foreground: .quiet
            ),
            // The owner's own answer did not land: quiet in the app,
            // where Approvals shows it still waiting.
            Row(kind: .approvalDecisionFailed(id: "appr_1"), foreground: .quiet),
            Row(
                kind: .approvalDecisionUpdateNeeded(id: "appr_1", side: .app),
                foreground: .quiet
            ),
            Row(
                kind: .notificationReplyFailed(conversationID: "c7"),
                foreground: .quiet
            ),
            // A finished run about another chat is quiet in the app;
            // about the open chat it refreshes it (its own test below).
            Row(
                kind: .runFinished(conversationID: "c7", runID: "r1"),
                foreground: .quiet
            ),
            Row(kind: .runBlocked(resetsAt: nil), foreground: .quiet),
            Row(kind: .identityChanged, foreground: .quiet),
            Row(kind: .soulChanged, foreground: .quiet),
            Row(kind: .runFailed, foreground: .quiet),
            Row(kind: .dailyIdeas, foreground: .quiet),
            Row(kind: .scheduleDisabled, foreground: .quiet),
            // A payload that does not decode is quiet in the app too:
            // a future kind must not banner by default.
            Row(kind: nil, foreground: .quiet),
        ]
    }

    func testEveryKindInTheForegroundAndTheBackground() {
        for row in rows {
            XCTAssertEqual(
                pushPresentation(
                    kind: row.kind, appInForeground: true, openConversationID: "c8"
                ),
                row.foreground,
                "foreground: \(String(describing: row.kind))"
            )
            XCTAssertEqual(
                pushPresentation(
                    kind: row.kind, appInForeground: false, openConversationID: "c8"
                ),
                .banner,
                "background: \(String(describing: row.kind))"
            )
        }
    }

    func testAFinishedRunAboutTheOpenChatRefreshesInsteadOfBannering() {
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: "r1"),
                appInForeground: true,
                openConversationID: "c7"
            ),
            .refreshOpenChat
        )
        // In the background the same push banners as it always did,
        // even about the chat that was last on screen.
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: "r1"),
                appInForeground: false,
                openConversationID: "c7"
            ),
            .banner
        )
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: nil),
                appInForeground: true,
                openConversationID: nil
            ),
            .quiet
        )
    }
}
