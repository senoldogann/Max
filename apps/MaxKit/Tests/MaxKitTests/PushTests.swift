import Foundation
import XCTest
@testable import MaxKit

/// The pure push parts: token hex encoding and the environment mapping.
/// No APNs, network or notification center.
final class PushTests: XCTestCase {

    // MARK: - Hex token

    func testHexTokenEncoding() {
        XCTAssertEqual(hexPushToken(Data([0x00, 0x0f, 0x10, 0xff, 0xab])), "000f10ffab")
        XCTAssertEqual(hexPushToken(Data([0xde, 0xad, 0xbe, 0xef])), "deadbeef")
    }

    func testHexTokenEncodingOfEmptyToken() {
        XCTAssertEqual(hexPushToken(Data()), "")
    }

    // MARK: - Environment

    /// A sample `embedded.mobileprovision` as the signed build embeds it:
    /// a binary signature around the XML plist naming `aps-environment`.
    private func provisioningProfile(environment: String) -> Data {
        let plist = """
            <?xml version="1.0" encoding="UTF-8"?>
            <plist version="1.0">
            <dict>
                <key>Entitlements</key>
                <dict>
                    <key>aps-environment</key>
                    <string>\(environment)</string>
                </dict>
            </dict>
            </plist>
            """
        return Data([0x30, 0x82, 0x01, 0x00, 0xbe, 0xef])
            + Data(plist.utf8)
            + Data([0x00, 0x01, 0xff])
    }

    func testDevelopmentProfileReadsSandbox() throws {
        let environment = try pushEnvironment(
            provisioningProfile: provisioningProfile(environment: "development")
        )
        XCTAssertEqual(environment, .sandbox)
        XCTAssertEqual(PushEnvironment.sandbox.rawValue, "sandbox")
    }

    func testDistributionProfileReadsProduction() throws {
        let environment = try pushEnvironment(
            provisioningProfile: provisioningProfile(environment: "production")
        )
        XCTAssertEqual(environment, .production)
        XCTAssertEqual(PushEnvironment.production.rawValue, "production")
    }

    /// App Store and TestFlight builds ship with no embedded profile;
    /// their tokens belong to production, not a guess.
    func testNoProfileReadsProduction() throws {
        XCTAssertEqual(try pushEnvironment(provisioningProfile: nil), .production)
    }

    /// The bytes hold a `<?xml` ... `</plist>` range, but the XML inside it
    /// is malformed, so the property list decoder rejects it.
    func testUnreadableProfileThrows() {
        let malformed = Data(
            "<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>a</plist>".utf8
        )
        XCTAssertThrowsError(
            try pushEnvironment(provisioningProfile: malformed)
        ) { error in
            XCTAssertEqual(error as? PushProvisioningError, .unreadableProfile)
        }
    }

    func testProfileWithoutPlistThrows() {
        XCTAssertThrowsError(
            try pushEnvironment(
                provisioningProfile: Data([0x30, 0x82, 0x01, 0x00])
            )
        ) { error in
            XCTAssertEqual(error as? PushProvisioningError, .missingPlist)
        }
    }

    func testProfileWithoutEnvironmentThrows() {
        let profile = Data("""
            <?xml version="1.0" encoding="UTF-8"?>
            <plist version="1.0">
            <dict>
                <key>Entitlements</key>
                <dict/>
            </dict>
            </plist>
            """.utf8)
        XCTAssertThrowsError(try pushEnvironment(provisioningProfile: profile)) { error in
            XCTAssertEqual(error as? PushProvisioningError, .missingEnvironment)
        }
    }

    func testProfileWithUnknownEnvironmentThrows() {
        let profile = provisioningProfile(environment: "staging")
        XCTAssertThrowsError(try pushEnvironment(provisioningProfile: profile)) { error in
            XCTAssertEqual(
                error as? PushProvisioningError, .unknownEnvironment("staging")
            )
        }
    }
}

extension PushTests {

    // MARK: - Payload decoding

    func testDecodesApprovalPayload() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL", "alert": ["title": "Max", "body": "Pay?"]],
            "kind": "approval",
            "approval_id": "appr_123",
            "summary": "Pay the invoice",
            "title_key": "browser_submit_form",
        ]
        XCTAssertEqual(
            pushKind(userInfo: payload),
            .approval(
                id: "appr_123", summary: "Pay the invoice", titleKey: .browserSubmitForm
            )
        )
    }

    func testDecodesAStoredTextApprovalTitleKey() {
        // Task 319 round 2: the title key rides the payload so the app
        // can refuse an Allow for a stored-text approval even if the
        // category said otherwise; an older engine sent none.
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL_OPEN"],
            "kind": "approval",
            "approval_id": "appr_124",
            "summary": "Memory: memory_append",
            "title_key": "memory_append",
        ]
        XCTAssertEqual(
            pushKind(userInfo: payload),
            .approval(id: "appr_124", summary: "Memory: memory_append", titleKey: .memoryAppend)
        )
        let older: [String: Any] = [
            "kind": "approval", "approval_id": "appr_125", "summary": "Pay?",
        ]
        XCTAssertEqual(
            pushKind(userInfo: older),
            .approval(id: "appr_125", summary: "Pay?", titleKey: nil)
        )
    }

    func testRejectsApprovalCategoryWithoutKind() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "approval_id": "appr_9",
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testRejectsNumericApprovalID() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "kind": "approval",
            "approval_id": 42,
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testDecodesRunFinishedWithItsChatAndBlocked() {
        let finished: [String: Any] = [
            "aps": ["alert": ["title": "Daily summary"]],
            "kind": "run_finished",
            "run_id": "r1",
            "conversation_id": "c7",
        ]
        XCTAssertEqual(
            pushKind(userInfo: finished), .runFinished(conversationID: "c7", runID: "r1")
        )
        // A finished run without its chat is not one tap can open.
        XCTAssertNil(pushKind(userInfo: ["kind": "run_finished"]))
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_blocked"]), .runBlocked(resetsAt: nil))
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_failed"]), .runFailed)
        XCTAssertEqual(pushKind(userInfo: ["kind": "schedule_disabled"]), .scheduleDisabled)
    }

    func testDecodesSoulChangedPayload() {
        // The exact shape maxd sends after a SOUL write (task 201): the
        // fixed title's localization key, the kind and the run id, and
        // none of the file's text.
        let payload: [String: Any] = [
            "aps": [
                "alert": ["title-loc-key": "Max changed its SOUL.md"],
                "sound": "default",
            ],
            "kind": "soul_changed",
            "run_id": "run-1",
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .soulChanged)
    }

    func testDecodesIdentityChangedPayload() {
        // Review-423: the identity twin of the soul_changed shape.
        let payload: [String: Any] = [
            "aps": [
                "alert": ["title-loc-key": "Max changed its IDENTITY.md"],
                "sound": "default",
            ],
            "kind": "identity_changed",
            "run_id": "run-1",
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .identityChanged)
    }

    func testDecodesBlockedResetTime() {
        let payload: [String: Any] = [
            "kind": "run_blocked",
            "run_id": "run-1",
            "resets_at": 1_796_883_000,
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .runBlocked(resetsAt: 1_796_883_000))
    }

    func testIgnoresNonIntegerBlockedResetTime() {
        let payload: [String: Any] = [
            "kind": "run_blocked",
            "run_id": "run-1",
            "resets_at": "tomorrow",
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .runBlocked(resetsAt: nil))
    }

    func testRejectsUnknownAndMalformedPayloads() {
        XCTAssertNil(pushKind(userInfo: [:]))
        XCTAssertNil(pushKind(userInfo: ["kind": "something_else"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": ""]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": true]))
        XCTAssertNil(pushKind(userInfo: ["aps": ["category": "OTHER"]]))
    }

    func testDecodesLocalFailedAnswerNotices() {
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_failed", "approval_id": "appr_1",
            ]),
            .approvalDecisionFailed(id: "appr_1")
        )
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_update_needed",
                "approval_id": "appr_1", "update_side": "app",
            ]),
            .approvalDecisionUpdateNeeded(id: "appr_1", side: .app)
        )
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_update_needed",
                "approval_id": "appr_1", "update_side": "mac",
            ]),
            .approvalDecisionUpdateNeeded(id: "appr_1", side: .mac)
        )
        XCTAssertNil(pushKind(userInfo: ["kind": "approval_decision_failed"]))
        XCTAssertNil(pushKind(userInfo: [
            "kind": "approval_decision_update_needed", "approval_id": "appr_1",
        ]))
        XCTAssertNil(pushKind(userInfo: [
            "kind": "approval_decision_update_needed",
            "approval_id": "appr_1", "update_side": "phone",
        ]))
    }
}

extension PushTests {

    // MARK: - Failed notification answers

    /// An answer from a notification that a 426 refuses earns a
    /// notice, so the owner sees it while the run waits. The notice
    /// names the side the 426 body names, in the update sentence the
    /// screens show.
    func testA426AnswerEarnsAnUpdateNoticeNamingTheSide() {
        let newEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":4}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: newEngine), .updateNeeded(side: .app)
        )
        let oldEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":2}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: oldEngine), .updateNeeded(side: .mac)
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(
                for: MaxClientError.http(statusCode: 426, body: "")
            ),
            .updateNeeded(side: .app)
        )
        let notice = ApprovalDecisionFailureNotice.updateNeeded(side: .mac)
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "en_US")),
            updateNeededMessage(side: .mac, locale: Locale(identifier: "en_US"))
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "tr")),
            updateNeededMessage(side: .mac, locale: Locale(identifier: "tr"))
        )
    }

    /// Every other failure reaches the owner too, never only a log
    /// line: the notice says the answer could not be sent and to open
    /// Max, in English and Turkish.
    func testOtherFailuresEarnACouldNotSendNotice() {
        let failures: [Error] = [
            URLError(.notConnectedToInternet),
            MaxClientError.http(statusCode: 401, body: "{}"),
            MaxClientError.http(statusCode: 500, body: "boom"),
            MaxClientError.invalidResponse,
            MaxClientError.tailnetUnreachable,
        ]
        for failure in failures {
            XCTAssertEqual(
                approvalDecisionFailureNotice(for: failure), .couldNotSend,
                "\(failure)"
            )
        }
        let notice = ApprovalDecisionFailureNotice.couldNotSend
        XCTAssertEqual(
            notice.title(locale: Locale(identifier: "en_US")),
            "Your answer didn’t reach Max"
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "en_US")),
            "Max couldn’t send your answer. Open Max to answer."
        )
        XCTAssertEqual(
            notice.title(locale: Locale(identifier: "tr")),
            "Yanıtın Max’e ulaşmadı"
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "tr")),
            "Yanıtın gönderilemedi. Yanıtlamak için Max’i aç."
        )
    }

    /// A 409 is final: the approval was already decided or timed out,
    /// so no notice sends the owner to an empty Approvals list. A proof
    /// failure already opens Approvals, so it earns no notice either.
    func testAlreadyDecidedAndProofFailuresEarnNoNotice() {
        XCTAssertNil(
            approvalDecisionFailureNotice(
                for: MaxClientError.http(statusCode: 409, body: "{}")
            )
        )
        XCTAssertNil(
            approvalDecisionFailureNotice(for: DeviceProofFailure.cancelled)
        )
    }

    /// The notice the adapter posts decodes back to the kind its tap
    /// routes on, and its identifier is stable per approval so repeats
    /// replace instead of stacking.
    func testNoticeUserInfoRoundTripsToItsTapKind() {
        let update = ApprovalDecisionFailureNotice.updateNeeded(side: .mac)
        XCTAssertEqual(
            pushKind(userInfo: update.userInfo(approvalID: "appr_7")),
            .approvalDecisionUpdateNeeded(id: "appr_7", side: .mac)
        )
        let failed = ApprovalDecisionFailureNotice.couldNotSend
        XCTAssertEqual(
            pushKind(userInfo: failed.userInfo(approvalID: "appr_7")),
            .approvalDecisionFailed(id: "appr_7")
        )
        XCTAssertEqual(
            update.requestIdentifier(approvalID: "appr_7"),
            failed.requestIdentifier(approvalID: "appr_7")
        )
        XCTAssertNotEqual(
            failed.requestIdentifier(approvalID: "appr_7"),
            failed.requestIdentifier(approvalID: "appr_8")
        )
    }
}

extension PushTests {

    // MARK: - Tap destinations

    /// A tap never forces the update-needed state: the 426 notice
    /// reconnects through the version gate and opens Approvals, so an
    /// old notice tapped after the owner updated drops nothing.
    func testTapDestinations() {
        XCTAssertEqual(
            pushDestination(for: .approval(id: "a", summary: nil, titleKey: nil)), .approvals
        )
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionFailed(id: "a")), .approvals
        )
        XCTAssertEqual(
            pushDestination(for: .runFinished(conversationID: "c7", runID: "r1")),
            .conversation("c7", runID: "r1")
        )
        XCTAssertEqual(
            pushDestination(for: .runFinished(conversationID: "c7", runID: nil)),
            .conversation("c7", runID: nil)
        )
        XCTAssertEqual(
            pushDestination(for: .secretRequest(conversationID: "c7")),
            .conversation("c7", runID: nil)
        )
        XCTAssertEqual(
            pushDestination(for: .secretRequest(conversationID: nil)), .activity
        )
        XCTAssertEqual(pushDestination(for: .runBlocked(resetsAt: nil)), .activity)
        XCTAssertEqual(pushDestination(for: .runFailed), .activity)
        XCTAssertEqual(pushDestination(for: .scheduleDisabled), .schedules)
        XCTAssertEqual(
            pushDestination(for: .identityChanged), .soulAndMemory(showing: .identity)
        )
        XCTAssertEqual(
            pushDestination(for: .soulChanged), .soulAndMemory(showing: .soul)
        )
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionUpdateNeeded(id: "a", side: .app)),
            .approvalsAfterVersionGate
        )
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionUpdateNeeded(id: "a", side: .mac)),
            .approvalsAfterVersionGate
        )
    }

    /// A soul_changed push carries only its kind, never the file's text, so its
    /// tap opens Soul and Memory on SOUL.md in the shared viewer (task 276): the
    /// routing names the file, so neither app has to guess which card to open.
    func testASoulChangedTapOpensSOULInTheSharedViewer() {
        let payload: [String: Any] = [
            "aps": ["alert": ["title-loc-key": "Max changed its SOUL.md"]],
            "kind": "soul_changed",
            "run_id": "run-1",
        ]
        let kind = pushKind(userInfo: payload)
        XCTAssertEqual(kind, .soulChanged)
        XCTAssertEqual(kind.map(pushDestination(for:)), .soulAndMemory(showing: .soul))
    }

    /// When the Approvals list loads, the failed-answer notices of
    /// approvals no longer pending come down; a still-pending
    /// approval keeps its notice and other notifications are untouched.
    func testStaleNoticeIdentifiers() {
        let delivered = [
            approvalDecisionFailureNoticeIdentifier(approvalID: "still-pending"),
            approvalDecisionFailureNoticeIdentifier(approvalID: "decided-elsewhere"),
            approvalDecisionFailureNoticeIdentifier(approvalID: "timed-out"),
            "some-other-notification",
        ]
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["still-pending"],
                pendingLimit: 30,
                deliveredIdentifiers: delivered
            ),
            [
                approvalDecisionFailureNoticeIdentifier(
                    approvalID: "decided-elsewhere"
                ),
                approvalDecisionFailureNoticeIdentifier(approvalID: "timed-out"),
            ]
        )
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: [],
                pendingLimit: 30,
                deliveredIdentifiers: ["some-other-notification"]
            ),
            []
        )
    }

    /// A pending page as long as its limit may have left pending
    /// approvals out, so it takes no notice down; one row fewer is
    /// known to be complete and does.
    func testAFullPendingPageTakesNoNoticeDown() {
        let delivered = [
            approvalDecisionFailureNoticeIdentifier(approvalID: "beyond-the-page")
        ]
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["a", "b", "c"],
                pendingLimit: 3,
                deliveredIdentifiers: delivered
            ),
            []
        )
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["a", "b"],
                pendingLimit: 3,
                deliveredIdentifiers: delivered
            ),
            delivered
        )
    }
}

extension PushTests {

    // MARK: - Presentation (task 229)

    func testAFinishedRunAboutTheOpenChatRefreshesInsteadOfBannering() {
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: "r1"),
                openConversationID: "c7"
            ),
            .refreshOpenChat
        )
    }

    func testAFinishedRunAboutAnotherChatBanners() {
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: "r1"),
                openConversationID: "c8"
            ),
            .banner
        )
        XCTAssertEqual(
            pushPresentation(
                kind: .runFinished(conversationID: "c7", runID: nil),
                openConversationID: nil
            ),
            .banner
        )
    }

    func testAnApprovalAlwaysBanners() {
        XCTAssertEqual(
            pushPresentation(
                kind: .approval(id: "appr_1", summary: nil, titleKey: nil),
                openConversationID: "c7"
            ),
            .banner
        )
    }

    func testEverythingElseBanners() {
        for kind: PushKind? in [
            .secretRequest(conversationID: "c7"),
            .runBlocked(resetsAt: nil),
            .runFailed,
            .scheduleDisabled,
            nil,
        ] {
            XCTAssertEqual(
                pushPresentation(kind: kind, openConversationID: "c7"), .banner
            )
        }
    }
}
