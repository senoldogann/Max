import Foundation
import XCTest
@testable import MaxKit

/// The approvals list's rows: source text, merged history, status and
/// category presentation, the status line and the chat's approval mode.
final class ApprovalListRowTests: ApprovalTestCase {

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
            (.pending, .payment, String(localized: "Pending", table: "Approvals", bundle: .module), .badgeYellow, .wallet),
            (.allowed, .send, String(localized: "Allowed", table: "Shared", bundle: .module), .statusGreen, .send),
            (.denied, .delete, String(localized: "Denied", table: "Shared", bundle: .module), .destructive, .fileText),
            (.expired, .systemSettings, String(localized: "Expired", table: "Shared", bundle: .module), .textSecondary, .settings),
            (.pending, .unknown(raw: "teleport"), String(localized: "Pending", table: "Approvals", bundle: .module), .badgeYellow, .more),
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

    /// Task 246: a history row carries the connector or app icon the
    /// engine named, not the category glyph, and names the site or app
    /// the decision touched.
    func testHistoryRowNamesItsIconAndTarget() {
        let site = approval(
            id: "a1", status: .allowed, category: .payment,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: "2026-12-10T04:31:00+00:00",
            titleArgs: ApprovalTitleArgs(site: "shop.example"), icon: .browser
        )
        XCTAssertEqual(approvalRowPresentation(for: site).icon, .globe)
        XCTAssertEqual(approvalTargetText(for: site), "shop.example")

        let app = approval(
            id: "a2", status: .denied, category: .desktopControl,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: "2026-12-10T04:31:00+00:00",
            titleArgs: ApprovalTitleArgs(app: "com.apple.Safari"), icon: .desktop
        )
        XCTAssertEqual(approvalRowPresentation(for: app).icon, .monitor)
        XCTAssertEqual(approvalTargetText(for: app), "Safari")
    }

    /// An approval whose title arguments name no target falls back to its
    /// Site or App detail row; a sensitive row and no row at all name
    /// nothing, so the history never invents a place.
    func testTargetTextFallsBackToDetailsOnly() {
        let detailed = approval(
            id: "a1", status: .allowed, category: .webBrowsing,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil,
            details: [ApprovalDetail(label: "Site", value: "news.example")]
        )
        XCTAssertEqual(approvalTargetText(for: detailed), "news.example")

        // App rows arrive as "Name (bundle.id)": caption the name,
        // never the bundle tail; a nameless row reads by bundle id.
        for (value, expected) in [
            ("Messages (com.apple.MobileSMS)", "Messages"),
            ("(com.apple.Safari)", "Safari"),
            ("com.apple.Safari", "Safari"),
        ] {
            let app = approval(
                id: "a4", status: .allowed, category: .desktopControl,
                createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil,
                details: [ApprovalDetail(label: "App", value: value)]
            )
            XCTAssertEqual(approvalTargetText(for: app), expected)
        }

        let sensitive = approval(
            id: "a2", status: .allowed, category: .webBrowsing,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil,
            details: [ApprovalDetail(label: "Site", value: "secret.example", sensitive: true)]
        )
        XCTAssertNil(approvalTargetText(for: sensitive))
        XCTAssertNil(approvalTargetText(for: approval(
            id: "a3", status: .expired, category: .send,
            createdAt: "2026-12-10T04:30:00+00:00", decidedAt: nil
        )))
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
            "\(String(localized: "Allowed", table: "Shared", bundle: .module)) · Today 09:05"
        )
        let unreadable = approval(
            id: "a2", status: .denied, category: .send, createdAt: "soon", decidedAt: nil
        )
        XCTAssertEqual(
            approvalStatusLine(for: unreadable, now: now, calendar: calendar, locale: Locale(identifier: "en_US")),
            String(localized: "Denied", table: "Shared", bundle: .module)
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
        scheduleID: String? = nil,
        titleArgs: ApprovalTitleArgs? = nil,
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail]? = nil
    ) -> Approval {
        Approval(
            id: id, runID: "r1", tool: "send_message", category: category,
            categories: [category],
            summary: "Send the reply to Acme", status: status,
            createdAt: createdAt, decidedAt: decidedAt, decidedByDevice: nil,
            conversationTitle: conversationTitle, scheduleID: scheduleID,
            titleArgs: titleArgs, icon: icon, details: details
        )
    }

    private func conversation(mode: String?) -> ConversationOut {
        ConversationOut(
            id: "c1", title: nil, createdAt: "2026-12-10T04:30:00+00:00",
            displayTitle: nil, lastMessageAt: nil, preview: nil, approvalMode: mode, origin: .chat, titleKind: .literal
        )
    }
}
