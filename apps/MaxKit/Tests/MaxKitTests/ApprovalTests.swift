import Foundation
import XCTest
@testable import MaxKit

/// The approval card's pure logic: transcript events, decisions and decoding.
final class ApprovalTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)

    private func running() -> ChatTranscript {
        startingRun(with: "Send the reply", at: now, in: .idle(messages: []))
    }

    private func requested(
        _ id: String, in transcript: ChatTranscript
    ) -> ChatTranscript {
        applying(
            .approvalRequested(ApprovalRequestedEvent(id: id, category: .send, categories: [.send], summary: "Send the reply to Acme")),
            at: now,
            to: transcript
        )
    }

    func testRequestedApprovalIsPendingAndTheAvatarWaits() {
        let transcript = requested("a1", in: running())

        XCTAssertEqual(transcript.approvals.count, 1)
        XCTAssertEqual(transcript.approvals[0].category, .send)
        XCTAssertEqual(transcript.approvals[0].summary, "Send the reply to Acme")
        XCTAssertEqual(transcript.approvals[0].status, .pending)
        XCTAssertEqual(transcript.approvals[0].afterMessageID, transcript.messages.last?.id)
        XCTAssertTrue(transcript.hasPendingApproval)
        XCTAssertEqual(
            resolveAvatarState(avatarSnapshot(of: transcript, isConnected: true)), .askRisky
        )

        let replayed = requested("a1", in: transcript)
        XCTAssertEqual(replayed.approvals.count, 1)
    }

    func testResolvedApprovalShowsItsFinalState() {
        for resolution in [ApprovalResolution.allowed, .denied, .expired] {
            let transcript = applying(
                .approvalResolved(id: "a1", status: resolution),
                at: now,
                to: requested("a1", in: running())
            )
            XCTAssertEqual(transcript.approvals[0].status, ApprovalStatus(resolution))
            XCTAssertFalse(transcript.hasPendingApproval)
        }
    }

    func testTwoApprovalsInOneRunResolveOneAtATime() {
        var transcript = requested("a1", in: running())
        transcript = requested("a2", in: transcript)
        XCTAssertEqual(transcript.approvals.map(\.id), ["a1", "a2"])
        XCTAssertTrue(transcript.hasPendingApproval)

        transcript = applying(
            .approvalResolved(id: "a1", status: .allowed), at: now, to: transcript
        )
        XCTAssertEqual(transcript.approvals.map(\.status), [.allowed, .pending])
        XCTAssertTrue(transcript.hasPendingApproval)

        transcript = applying(
            .approvalResolved(id: "a2", status: .denied), at: now, to: transcript
        )
        XCTAssertEqual(transcript.approvals.map(\.status), [.allowed, .denied])
        XCTAssertFalse(transcript.hasPendingApproval)
    }

    func testDecisionFlowMarksDecidingThenTheFinalState() throws {
        var transcript = decidingApproval(id: "a1", in: requested("a1", in: running()))
        XCTAssertTrue(transcript.approvals[0].isDeciding)

        let decided = try JSONDecoder().decode(
            Approval.self, from: Data(Self.decidedJSON.utf8)
        )
        transcript = decidedApproval(decided, in: transcript)
        XCTAssertEqual(transcript.approvals[0].status, .allowed)
        XCTAssertFalse(transcript.approvals[0].isDeciding)
        XCTAssertNil(transcript.approvals[0].decisionError)
    }

    func testChatDecisionFailureUsesTheAppsOwnWords() {
        XCTAssertEqual(
            approvalDecisionErrorText(
                for: MaxClientError.http(statusCode: 409, body: #"{"detail":"engine words"}"#)
            ),
            String(localized: "This approval is no longer pending.", bundle: .module)
        )
        let proxyDown = MaxClientError.http(statusCode: 502, body: "<html>Bad Gateway</html>")
        XCTAssertEqual(approvalDecisionErrorText(for: proxyDown), ownerFacingErrorText(for: proxyDown))
    }

    func testFailedDecisionKeepsTheCardPendingWithTheAppsOwnWords() {
        // The engine's own detail must not reach the card, even when it
        // happens to word the same outcome: a 409 reads as the app's own
        // sentence, never as the detail maxd answered with.
        let message = approvalDecisionErrorText(
            for: MaxClientError.http(
                statusCode: 409,
                body: #"{"detail":"engine words"}"#
            )
        )
        XCTAssertEqual(message, String(localized: "This approval is no longer pending.", bundle: .module))

        var transcript = decidingApproval(id: "a1", in: requested("a1", in: running()))
        transcript = failingApprovalDecision(id: "a1", message: message, in: transcript)
        XCTAssertEqual(transcript.approvals[0].status, .pending)
        XCTAssertFalse(transcript.approvals[0].isDeciding)
        XCTAssertEqual(transcript.approvals[0].decisionError, message)

        let resolved = applying(
            .approvalResolved(id: "a1", status: .expired), at: now, to: transcript
        )
        let failedLate = failingApprovalDecision(id: "a1", message: message, in: resolved)
        XCTAssertEqual(failedLate.approvals[0].status, .expired)
        XCTAssertNil(failedLate.approvals[0].decisionError)
    }

    func testApprovalDecodesApprovalOut() throws {
        let approval = try JSONDecoder().decode(
            Approval.self, from: Data(Self.decidedJSON.utf8)
        )
        XCTAssertEqual(approval.id, "a1")
        XCTAssertEqual(approval.runID, "r1")
        XCTAssertEqual(approval.tool, "send_message")
        XCTAssertEqual(approval.category, .send)
        XCTAssertEqual(approval.summary, "Send the reply to Acme")
        XCTAssertEqual(approval.status, .allowed)
        XCTAssertEqual(approval.createdAt, "2026-12-10T04:30:00+00:00")
        XCTAssertEqual(approval.decidedAt, "2026-12-10T04:30:05+00:00")
        XCTAssertEqual(approval.decidedByDevice, 3)
        XCTAssertNil(approval.conversationID)
        XCTAssertNil(approval.conversationTitle)
        XCTAssertNil(approval.scheduleID)

        let pending = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a2","run_id":"r1","tool":"delete_file","category":"delete","summary":"Delete 12 notes","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(pending.status, .pending)
        XCTAssertNil(pending.decidedAt)
        XCTAssertNil(pending.decidedByDevice)
    }

    func testApprovalDecodesItsSource() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a3","run_id":"r2","tool":"send_message","category":"send","summary":"Send the plan","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null,"conversation_id":"c1","conversation_title":"Trip plan","schedule_id":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.conversationID, "c1")
        XCTAssertEqual(approval.conversationTitle, "Trip plan")
        XCTAssertNil(approval.scheduleID)
    }

    /// An unknown category from a newer engine decodes over REST instead
    /// of dropping the whole approvals list, and round-trips unchanged.
    func testUnknownCategoryDecodesFromRESTAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a9","run_id":"r1","tool":"teleport","category":"teleport","summary":"Teleport","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.category, .unknown(raw: "teleport"))
        XCTAssertTrue(approval.category.isUnknown)
        XCTAssertEqual(approval.category.rawValue, "teleport")

        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.category, .unknown(raw: "teleport"))
    }

    func testApprovalDecodesItsCardPresentation() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a4","run_id":"r2","tool":"browser_act","category":"payment","summary":"Payment: \"click\"","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null,"title_key":"browser_submit_form","title_args":{"site":"shop.example","control":"Pay now"},"icon":"browser","details":[{"label":"Site","value":"shop.example","sensitive":false},{"label":"Typed text","value":"•••••••• (4 characters)","sensitive":true}]}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.titleKey, .browserSubmitForm)
        XCTAssertEqual(approval.titleArgs?.site, "shop.example")
        XCTAssertEqual(approval.titleArgs?.control, "Pay now")
        XCTAssertEqual(approval.icon, .browser)
        XCTAssertEqual(approval.details?.count, 2)
        XCTAssertEqual(approval.details?.last?.sensitive, true)
    }

    /// Every category an approval covers decodes from the approvals list,
    /// in the engine's order, with the single category the most specific.
    func testApprovalDecodesEveryCategory() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a5","run_id":"r1","tool":"browser_act","category":"send","categories":["web_browsing","desktop_control","send"],"summary":"Send","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.category, .send)
        XCTAssertEqual(approval.categories, [.webBrowsing, .desktopControl, .send])
        XCTAssertEqual(
            approvalCategoryLine(approval.categories, locale: Locale(identifier: "en_US")),
            "Web browsing · Mac control · Send"
        )
        XCTAssertEqual(
            approvalCategoryLine(approval.categories, locale: Locale(identifier: "tr")),
            "Web’de gezinme · Mac’i kontrol etme · Gönder"
        )

        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.categories, approval.categories)
    }

    /// An older engine sent no categories array, and an empty one covers
    /// nothing: both read as the single category, never fewer than today.
    func testApprovalWithoutCategoriesReadsAsTheSingleCategory() throws {
        for extra in ["", #","categories":[]"#] {
            let approval = try JSONDecoder().decode(
                Approval.self,
                from: Data(
                    "{\"id\":\"a6\",\"run_id\":\"r1\",\"tool\":\"memory_write\",\"category\":\"memory\"\(extra),\"summary\":\"Remember\",\"status\":\"pending\",\"created_at\":\"2026-12-10T04:31:00+00:00\",\"decided_at\":null,\"decided_by_device\":null}"
                        .utf8
                )
            )
            XCTAssertEqual(approval.categories, [.memory])
        }
    }

    /// An unknown value in the array decodes as `.unknown` and round-trips,
    /// instead of dropping the whole approvals list.
    func testUnknownCategoryInTheArrayDecodesAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a7","run_id":"r1","tool":"teleport","category":"send","categories":["desktop_control","teleport","send"],"summary":"Send","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(
            approval.categories, [.desktopControl, .unknown(raw: "teleport"), .send]
        )
        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.categories, approval.categories)
    }

    /// The card shows one Category row per covered category: the engine's
    /// single Category detail row is replaced by the full set at its
    /// position, and with no details the category rows stand alone.
    func testCardRowsShowEveryCategory() {
        let categories: [ApprovalCategory] = [.desktopControl, .send]
        let english = Locale(identifier: "en_US")

        let withDetails = approvalCardRows(
            categories: categories,
            details: [
                ApprovalDetail(label: "App", value: "Mail"),
                ApprovalDetail(label: "Category", value: "Send"),
                ApprovalDetail(label: "Button", value: "Send now"),
            ],
            locale: english
        )
        XCTAssertEqual(
            withDetails.map(\.label),
            ["App", "Category", "Category", "Button"]
        )
        XCTAssertEqual(
            withDetails.map(\.value),
            ["Mail", "Mac control", "Send", "Send now"]
        )

        let bare = approvalCardRows(categories: categories, details: [], locale: english)
        XCTAssertEqual(bare.map(\.label), ["Category", "Category"])
        XCTAssertEqual(bare.map(\.value), ["Mac control", "Send"])

        let single = approvalCardRows(categories: [.send], details: [], locale: english)
        XCTAssertEqual(single.count, 1)
        XCTAssertEqual(single[0].value, "Send")
    }

    func testUnknownApprovalIconDecodesAsUnknown() throws {
        let icon = try JSONDecoder().decode(ApprovalIcon.self, from: Data(#""hologram""#.utf8))
        XCTAssertEqual(icon, .unknown("hologram"))
        XCTAssertEqual(approvalIconGlyph(icon), .shieldCheck)
    }

    func testUnknownApprovalTitleKeyDecodesAsUnknown() throws {
        let key = try JSONDecoder().decode(
            ApprovalTitleKey.self, from: Data(#""browser_frobnicate""#.utf8)
        )
        XCTAssertEqual(key, .unknown("browser_frobnicate"))
    }

    func testTitleTextWordsTheKindInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let form = ApprovalTitleArgs(site: "shop.example", control: "Pay now")
        XCTAssertEqual(
            approvalTitleText(
                key: .browserSubmitForm, args: form, category: .payment, locale: english
            ),
            "Allow Max to submit the form with “Pay now” on shop.example?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .browserSubmitForm, args: form, category: .payment, locale: turkish
            ),
            "Max, “Pay now” ile shop.example üzerindeki formu göndersin mi?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .memoryEdit, args: ApprovalTitleArgs(file: "SOUL.md"),
                category: .systemSettings, locale: turkish
            ),
            "Max, SOUL.md dosyasını yeniden yazsın mı?"
        )
        // A bundle id reads as the app's name in the question.
        XCTAssertEqual(
            approvalTitleText(
                key: .desktopControlApp, args: ApprovalTitleArgs(app: "com.apple.Safari"),
                category: .desktopControl, locale: english
            ),
            "Allow Max to control Safari?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .desktopControlApp, args: ApprovalTitleArgs(app: "com.apple.Safari"),
                category: .desktopControl, locale: turkish
            ),
            "Max, Safari uygulamasını kontrol etsin mi?"
        )
        // An unknown or missing kind reads as the generic question.
        XCTAssertEqual(
            approvalTitleText(
                key: nil, args: ApprovalTitleArgs(), category: .send, locale: turkish
            ),
            "Max bunu göndersin mi?"
        )
    }

    func testBundleIDsReadAsAppNames() {
        XCTAssertEqual(displayName(forBundleID: "com.apple.Safari"), "Safari")
        XCTAssertEqual(displayName(forBundleID: "com.apple.mail"), "Mail")
        XCTAssertEqual(displayName(forBundleID: "com.microsoft.VSCode"), "VSCode")
        XCTAssertEqual(displayName(forBundleID: "Safari"), "Safari")
        XCTAssertEqual(displayName(forBundleID: ""), "")
    }

    func testActionIDsReadAsWordsInBothLanguages() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(approvalActionLabel("click", locale: english), "Click")
        XCTAssertEqual(approvalActionLabel("press", locale: english), "Press a key")
        XCTAssertEqual(approvalActionLabel("memory_append", locale: english), "Append to memory")
        let sent: [(String, String)] = [
            ("upload", "Upload a file"), ("upload_run_file", "Upload a downloaded file"),
            ("memory_write", "Rewrite memory"), ("memory_recall", "Read memory"),
            ("goal_list", "Read goals"), ("goal_create", "Create a goal"),
            ("goal_update_progress", "Update a goal"), ("schedule_list", "Read schedules"),
            ("schedule_create", "Create a schedule"), ("schedule_delete", "Delete a schedule"),
            ("read", "Read"), ("send", "Send"),
        ]
        for (id, words) in sent {
            XCTAssertEqual(approvalActionLabel(id, locale: english), words, id)
            XCTAssertNotEqual(approvalActionLabel(id, locale: turkish), "Eylem", id)
            XCTAssertNotEqual(approvalActionLabel(id, locale: turkish), words, id)
        }
        XCTAssertEqual(approvalActionLabel("frobnicate", locale: english), "Act")
        XCTAssertEqual(approvalActionLabel("click", locale: turkish), "Tıklama")
        XCTAssertEqual(approvalActionLabel("frobnicate", locale: turkish), "Eylem")
    }

    func testCardRowsKeepTheExactBundleIDAndNameTheAction() {
        let english = Locale(identifier: "en_US")
        let rows = approvalCardRows(
            categories: [.desktopControl],
            details: [
                ApprovalDetail(label: "App", value: "com.apple.Safari"),
                ApprovalDetail(label: "Action", value: "click"),
                ApprovalDetail(label: "Action", value: "frobnicate"),
            ],
            locale: english
        )
        XCTAssertEqual(rows.map(\.label), ["Category", "App", "Action", "Action"])
        XCTAssertEqual(rows.map(\.value), ["Mac control", "com.apple.Safari", "Click", "Act"])
    }

    func testDetailRowsMaskSensitiveValuesAndLocalizeLabels() {
        let rows = approvalDetailRows(
            [
                ApprovalDetail(label: "Site", value: "shop.example"),
                ApprovalDetail(label: "Typed text", value: "secret", sensitive: true),
                ApprovalDetail(label: "Custom", value: "kept"),
            ],
            locale: Locale(identifier: "tr")
        )
        XCTAssertEqual(rows[0], ApprovalDetailRow(label: "Site", value: "shop.example"))
        XCTAssertEqual(rows[1].label, "Yazılan metin")
        XCTAssertEqual(rows[1].value, "••••••••")
        XCTAssertEqual(rows[2], ApprovalDetailRow(label: "Custom", value: "kept"))
    }

    func testNotificationOffersAllowOnlyWhenTheSummaryNamesTheAction() {
        // Task 319 round 2: a stored-text approval (memory, goal and
        // schedule writes, the SOUL.md write among them) opens its card
        // instead of offering Allow from the notification summary, and
        // so does any kind this build does not know.
        for key: ApprovalTitleKey in [
            .browserOpenSite, .browserReadSite, .browserUseControl, .browserSubmitForm,
            .desktopReadApp, .desktopControlApp, .settingsChange, .goalRead,
        ] {
            XCTAssertTrue(approvalNotificationOffersAllow(key), key.rawValue)
        }
        for key: ApprovalTitleKey in [
            .memoryAppend, .memoryEdit, .goalUpdate, .generic,
            .unknown("schedule_create"), .unknown("a_newer_kind"),
        ] {
            XCTAssertFalse(approvalNotificationOffersAllow(key), key.rawValue)
        }
        XCTAssertFalse(approvalNotificationOffersAllow(nil))
        XCTAssertFalse(
            approvalNotificationOffersAllow(ApprovalTitleKey(rawValue: "schedule_create"))
        )
    }

    func testListRowShowsDetailsWhenTheSummaryDoesNotNameTheAction() {
        // Task 319 round 3: a notification's Open lands on the approvals
        // list, whose row offered Allow beside only the summary; for
        // every kind the notification may not allow, the row shows the
        // detail rows in full first.
        for key: ApprovalTitleKey in [
            .memoryAppend, .memoryEdit, .goalUpdate, .generic,
            .unknown("schedule_create"), .unknown("a_newer_kind"),
        ] {
            XCTAssertTrue(approvalListRowShowsDetails(key), key.rawValue)
        }
        XCTAssertTrue(approvalListRowShowsDetails(nil))
        for key: ApprovalTitleKey in [
            .browserOpenSite, .browserReadSite, .browserUseControl, .browserSubmitForm,
            .desktopReadApp, .desktopControlApp, .settingsChange, .goalRead,
        ] {
            XCTAssertFalse(approvalListRowShowsDetails(key), key.rawValue)
        }
    }

    func testNotificationAllowIsRecheckedFromTheCarriedTitleKind() {
        // Task 319 round 3: the Mac handler allowed anything carrying
        // the Allow action, including a notification an older app
        // posted before the open-only category existed.
        XCTAssertTrue(approvalNotificationAllowPermitted(titleKeyRawValue: "browser_open_site"))
        XCTAssertTrue(approvalNotificationAllowPermitted(titleKeyRawValue: "goal_read"))
        XCTAssertFalse(approvalNotificationAllowPermitted(titleKeyRawValue: "memory_append"))
        XCTAssertFalse(approvalNotificationAllowPermitted(titleKeyRawValue: "schedule_create"))
        XCTAssertFalse(approvalNotificationAllowPermitted(titleKeyRawValue: "a_newer_kind"))
        XCTAssertFalse(approvalNotificationAllowPermitted(titleKeyRawValue: nil))
    }

    func testStoredTextDetailLabelsLocalize() {
        let labels = [
            "Title", "Prompt", "Progress note", "When", "Timezone", "Goal category", "Status",
        ]
        let rows = approvalDetailRows(
            labels.map { ApprovalDetail(label: $0, value: "x") },
            locale: Locale(identifier: "tr")
        )
        XCTAssertEqual(
            rows.map(\.label),
            [
                "Başlık", "İstem", "İlerleme notu", "Ne zaman", "Saat dilimi",
                "Hedef kategorisi", "Durum",
            ]
        )
        let english = approvalDetailRows(
            labels.map { ApprovalDetail(label: $0, value: "x") },
            locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(english.map(\.label), labels)
    }

    func testTranscriptCarriesTheCardPresentation() {
        let transcript = applying(
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .payment, categories: [.webBrowsing, .payment],
                    summary: "Payment",
                    titleKey: .browserSubmitForm,
                    titleArgs: ApprovalTitleArgs(site: "shop.example", control: "Pay now"),
                    icon: .browser,
                    details: [ApprovalDetail(label: "Site", value: "shop.example")]
                )
            ),
            at: now,
            to: running()
        )
        XCTAssertEqual(transcript.approvals[0].categories, [.webBrowsing, .payment])
        XCTAssertEqual(transcript.approvals[0].titleKey, .browserSubmitForm)
        XCTAssertEqual(transcript.approvals[0].titleArgs.control, "Pay now")
        XCTAssertEqual(transcript.approvals[0].icon, .browser)
        XCTAssertEqual(transcript.approvals[0].details.count, 1)
    }

    func testSourceTextNamesTheChatOrScheduledJob() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let chat = approval(
            id: "a1", status: .pending, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil,
            conversationTitle: "Trip plan"
        )
        XCTAssertEqual(approvalSourceText(for: chat, locale: english), "Chat: Trip plan")
        XCTAssertEqual(approvalSourceText(for: chat, locale: turkish), "Sohbet: Trip plan")
        let scheduled = approval(
            id: "a2", status: .pending, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil,
            conversationTitle: "Summarize", scheduleID: "s1"
        )
        XCTAssertEqual(
            approvalSourceText(for: scheduled, locale: english), "Scheduled: Summarize"
        )
        XCTAssertEqual(
            approvalSourceText(for: scheduled, locale: turkish), "Zamanlanmış iş: Summarize"
        )
        let untitled = approval(
            id: "a3", status: .pending, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil
        )
        XCTAssertEqual(approvalSourceText(for: untitled, locale: english), "Chat: New chat")
        let untitledScheduled = approval(
            id: "a4", status: .pending, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil, scheduleID: "s1"
        )
        XCTAssertEqual(
            approvalSourceText(for: untitledScheduled, locale: english),
            "Scheduled: Scheduled work"
        )
    }

    func testHistoryMergesEveryStatusNewestDecisionFirst() {
        let allowed = approval(
            id: "a1", status: .allowed, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: "2026-12-10T04:40:00+00:00"
        )
        let denied = approval(
            id: "a2", status: .denied, category: .send,
            createdAt: "2026-12-10T04:35:00+00:00", decidedAt: "2026-12-10T04:36:00+00:00"
        )
        let expired = approval(
            id: "a3", status: .expired, category: .send,
            createdAt: "2026-12-10T04:20:00+00:00", decidedAt: nil
        )

        let history = mergedApprovalHistory([[allowed], [denied], [expired]])

        XCTAssertEqual(history.map(\.id), ["a1", "a2", "a3"])
        XCTAssertEqual(mergedApprovalHistory([[], [], []]), [])
    }

    func testRowPresentationReadsByStatusAndCategory() {
        let cases: [(ApprovalStatus, ApprovalCategory, String, MaxTheme.ColorToken, MaxIcon)] = [
            (.pending, .payment, String(localized: "Pending", bundle: .module), .badgeYellow, .wallet),
            (.allowed, .send, String(localized: "Allowed", bundle: .module), .statusGreen, .send),
            (.denied, .delete, String(localized: "Denied", bundle: .module), .destructive, .fileText),
            (.expired, .systemSettings, String(localized: "Expired", bundle: .module), .textSecondary, .settings),
            (.pending, .unknown(raw: "teleport"), String(localized: "Pending", bundle: .module), .badgeYellow, .more),
        ]
        for (status, category, text, color, icon) in cases {
            let row = approvalRowPresentation(
                for: approval(
                    id: "a1", status: status, category: category,
                    createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil
                )
            )
            XCTAssertEqual(row.statusText, text)
            XCTAssertEqual(row.statusColor, color)
            XCTAssertEqual(row.icon, icon)
        }
    }

    func testStatusLineNamesTheStatusThenWhenItWasDecided() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        let now = try isoDate("2026-12-10T12:00:00+00:00")
        let decided = approval(
            id: "a1", status: .allowed, category: .send,
            createdAt: "2026-12-10T08:00:00+00:00", decidedAt: "2026-12-10T09:05:00+00:00"
        )
        XCTAssertEqual(
            approvalStatusLine(for: decided, now: now, calendar: calendar, locale: Locale(identifier: "en_US")),
            "\(String(localized: "Allowed", bundle: .module)) · Today 09:05"
        )
        let unreadable = approval(
            id: "a2", status: .denied, category: .send, createdAt: "soon", decidedAt: nil
        )
        XCTAssertEqual(
            approvalStatusLine(for: unreadable, now: now, calendar: calendar, locale: Locale(identifier: "en_US")),
            String(localized: "Denied", bundle: .module)
        )
    }

    func testConversationApprovalModeParsesOnlyKnownModes() {
        XCTAssertEqual(conversationApprovalMode(conversation(mode: "ask_risky")), .askRisky)
        XCTAssertEqual(conversationApprovalMode(conversation(mode: "full_auto")), .fullAuto)
        XCTAssertNil(conversationApprovalMode(conversation(mode: nil)))
        XCTAssertNil(conversationApprovalMode(conversation(mode: "sometimes")))
    }

    private func approval(
        id: String,
        status: ApprovalStatus,
        category: ApprovalCategory,
        createdAt: String,
        decidedAt: String?,
        conversationTitle: String? = nil,
        scheduleID: String? = nil
    ) -> Approval {
        Approval(
            id: id, runID: "r1", tool: "send_message", category: category,
            categories: [category],
            summary: "Send the reply to Acme", status: status,
            createdAt: createdAt, decidedAt: decidedAt, decidedByDevice: nil,
            conversationTitle: conversationTitle, scheduleID: scheduleID
        )
    }

    private func conversation(mode: String?) -> ConversationOut {
        ConversationOut(
            id: "c1", title: nil, createdAt: "2026-12-10T04:30:00+00:00",
            displayTitle: nil, lastMessageAt: nil, preview: nil, approvalMode: mode, origin: .chat, titleKind: .literal
        )
    }

    func testCategoryLabels() {
        XCTAssertEqual(
            ApprovalCategory.webBrowsing.label,
            String(localized: "Web browsing", bundle: .module)
        )
        XCTAssertEqual(
            ApprovalCategory.desktopControl.label,
            String(localized: "Mac control", bundle: .module)
        )
        XCTAssertEqual(ApprovalCategory.memory.label, String(localized: "Memory", bundle: .module))
        XCTAssertEqual(ApprovalCategory.payment.label, String(localized: "Payment", bundle: .module))
        XCTAssertEqual(ApprovalCategory.send.label, String(localized: "Send", bundle: .module))
        XCTAssertEqual(ApprovalCategory.delete.label, String(localized: "Delete", bundle: .module))
        XCTAssertEqual(
            ApprovalCategory.systemSettings.label,
            String(localized: "System settings", bundle: .module)
        )
        XCTAssertEqual(
            ApprovalCategory.unknown(raw: "teleport").label,
            String(localized: "Unknown", bundle: .module)
        )
    }

    /// The unknown-category note's English and Turkish copy, resolved from
    /// the catalog: the card shows this line instead of offering Allow.
    func testUnknownCategoryNote() {
        let key: String.LocalizationValue =
            "Max asks about an action this app does not know yet; update this app to allow it."
        XCTAssertEqual(
            englishString(key),
            "Max asks about an action this app does not know yet; update this app to allow it."
        )
        let turkish = String(localized: LocalizedStringResource(
            key, locale: Locale(identifier: "tr"), bundle: .module
        ))
        XCTAssertEqual(
            turkish,
            "Max, bu uygulamanın henüz bilmediği bir işlem için onay istiyor; izin vermek için bu uygulamayı güncelle."
        )
    }

    /// The category labels' English copy, resolved from the catalog in
    /// en_US: the labels above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testCategoryLabelsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Web browsing"), "Web browsing")
        XCTAssertEqual(englishString("Mac control"), "Mac control")
        XCTAssertEqual(englishString("Memory"), "Memory")
        XCTAssertEqual(englishString("Payment"), "Payment")
        XCTAssertEqual(englishString("Send"), "Send")
        XCTAssertEqual(englishString("Delete"), "Delete")
        XCTAssertEqual(englishString("System settings"), "System settings")
        XCTAssertEqual(englishString("Unknown"), "Unknown")
    }

    private static let decidedJSON =
        #"{"id":"a1","run_id":"r1","tool":"send_message","category":"send","summary":"Send the reply to Acme","status":"allowed","created_at":"2026-12-10T04:30:00+00:00","decided_at":"2026-12-10T04:30:05+00:00","decided_by_device":3}"#

    /// The new category labels' Turkish copy, resolved from the catalog:
    /// the words `docs/permissions.md` gives the permission rows.
    func testCategoryLabelsInTurkish() {
        let turkish = Locale(identifier: "tr")
        func string(_ key: String.LocalizationValue) -> String {
            String(localized: LocalizedStringResource(key, locale: turkish, bundle: .module))
        }
        XCTAssertEqual(string("Web browsing"), "Web’de gezinme")
        XCTAssertEqual(string("Mac control"), "Mac’i kontrol etme")
        XCTAssertEqual(string("Category"), "Kategori")
    }

    /// The status texts' English copy, pinned in en_US.
    func testStatusTextsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Pending"), "Pending")
        XCTAssertEqual(englishString("Allowed"), "Allowed")
        XCTAssertEqual(englishString("Denied"), "Denied")
        XCTAssertEqual(englishString("Expired"), "Expired")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
