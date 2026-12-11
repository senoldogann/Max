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
            .approvalRequested(ApprovalRequestedEvent(id: id, category: .send, summary: "Send the reply to Acme")),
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

    func testFailedDecisionKeepsTheCardPendingWithMaxdsMessage() {
        let message = decisionErrorMessage(
            for: MaxClientError.http(
                statusCode: 409,
                body: #"{"detail":"This approval is no longer pending."}"#
            )
        )
        XCTAssertEqual(message, "This approval is no longer pending.")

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

    func testUnknownApprovalIconDecodesAsGeneric() throws {
        let icon = try JSONDecoder().decode(ApprovalIcon.self, from: Data(#""hologram""#.utf8))
        XCTAssertEqual(icon, .generic)
    }

    func testUnknownApprovalTitleKeyDecodesAsGeneric() throws {
        let key = try JSONDecoder().decode(
            ApprovalTitleKey.self, from: Data(#""browser_frobnicate""#.utf8)
        )
        XCTAssertEqual(key, .generic)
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
        // An unknown or missing kind reads as the generic question.
        XCTAssertEqual(
            approvalTitleText(
                key: nil, args: ApprovalTitleArgs(), category: .send, locale: turkish
            ),
            "Max bunu göndersin mi?"
        )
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

    func testTranscriptCarriesTheCardPresentation() {
        let transcript = applying(
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .payment, summary: "Payment",
                    titleKey: .browserSubmitForm,
                    titleArgs: ApprovalTitleArgs(site: "shop.example", control: "Pay now"),
                    icon: .browser,
                    details: [ApprovalDetail(label: "Site", value: "shop.example")]
                )
            ),
            at: now,
            to: running()
        )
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
            (.expired, .systemSettings, String(localized: "Expired", bundle: .module), .textTertiary, .settings),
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
        XCTAssertEqual(englishString("Payment"), "Payment")
        XCTAssertEqual(englishString("Send"), "Send")
        XCTAssertEqual(englishString("Delete"), "Delete")
        XCTAssertEqual(englishString("System settings"), "System settings")
        XCTAssertEqual(englishString("Unknown"), "Unknown")
    }

    private static let decidedJSON =
        #"{"id":"a1","run_id":"r1","tool":"send_message","category":"send","summary":"Send the reply to Acme","status":"allowed","created_at":"2026-12-10T04:30:00+00:00","decided_at":"2026-12-10T04:30:05+00:00","decided_by_device":3}"#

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
