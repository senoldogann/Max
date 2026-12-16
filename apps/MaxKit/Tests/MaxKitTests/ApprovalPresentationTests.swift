import Foundation
import XCTest
@testable import MaxKit

/// The approval card's presentation: icon, title question, category labels
/// and status texts in English and Turkish.
final class ApprovalPresentationTests: ApprovalTestCase {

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

    func testPageQuestionKeepsTheSiteAndRequiresOpeningTheCard() throws {
        let wire = #"{"type":"approval_requested","approval_id":"a","category":"send","summary":"Fetch","title_key":"web_fetch_send","title_args":{"site":"example.org"},"ask_reason":"tainted"}"#
        let row = try JSONDecoder().decode(RunEvent.self, from: Data(wire.utf8))
        guard case .approvalRequested(let event) = row else { return XCTFail("Missing card") }
        XCTAssertEqual(event.askReason, "tainted")
        XCTAssertEqual(approvalReasonText(event.askReason, locale: Locale(identifier: "en")),
                       "Max asks even with Allow because this chat may include outside content.")
        XCTAssertEqual(approvalReasonText(event.askReason, locale: Locale(identifier: "tr")),
                       "Bu sohbette dışarıdan içerik olabileceği için Max, izin versen de onay istiyor.")
        XCTAssertNil(approvalReasonText("future", locale: .current))
        XCTAssertNil(approvalReasonText(nil, locale: .current))
        XCTAssertFalse(approvalNotificationOffersAllow(event.titleKey))
        XCTAssertTrue(approvalListRowShowsDetails(event.titleKey))
        for (locale, title) in [("en", "Max open this page?"), ("tr", "Max bu sayfayı açsın mı?")] {
            XCTAssertEqual(
                approvalTitleText(key: event.titleKey, args: event.titleArgs, category: event.category,
                                  locale: Locale(identifier: locale)),
                title + " example.org"
            )
        }
    }

    func testApprovalReasonIsOptionalForBothReaderGenerations() throws {
        struct OlderRow: Decodable { let id: String; let status: String; let summary: String }
        let old = #"{"id":"a","run_id":"r","tool":"web_fetch","category":"send","summary":"Page","status":"pending","created_at":"2026-12-15T00:00:00Z"}"#
        var row = try JSONDecoder().decode(Approval.self, from: Data(old.utf8))
        XCTAssertNil(row.askReason)
        for reason in ["tainted", "future"] {
            row.askReason = reason
            let wire = try JSONEncoder().encode(row)
            XCTAssertEqual(try JSONDecoder().decode(Approval.self, from: wire).askReason, reason)
            XCTAssertEqual(try JSONDecoder().decode(OlderRow.self, from: wire).status, "pending")
        }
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

    func testCalendarTitlesNameTheItemInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let event = ApprovalTitleArgs(control: "Dentist")
        let reminder = ApprovalTitleArgs(control: "Buy milk")
        XCTAssertEqual(
            approvalTitleText(
                key: .calendarCreateEvent, args: event, category: .systemSettings, locale: english
            ),
            "Allow Max to add “Dentist” to your calendar?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .calendarCreateEvent, args: event, category: .systemSettings, locale: turkish
            ),
            "Max, takvimine “Dentist” etkinliğini eklesin mi?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .calendarCreateReminder, args: reminder, category: .systemSettings,
                locale: english
            ),
            "Allow Max to add “Buy milk” to your reminders?"
        )
        XCTAssertEqual(
            approvalTitleText(
                key: .calendarCreateReminder, args: ApprovalTitleArgs(), category: .systemSettings,
                locale: turkish
            ),
            "Max bir anımsatıcı eklesin mi?"
        )
        XCTAssertEqual(approvalIconGlyph(.calendar), .calendar)
        let rows = approvalDetailRows(
            [
                ApprovalDetail(label: "When", value: "2026-12-17 15:00-16:00"),
                // Found by review-429: the card now shows where the event is.
                ApprovalDetail(label: "Location", value: "Clinic"),
            ],
            locale: turkish
        )
        XCTAssertEqual(rows[0].label, "Ne zaman")
        XCTAssertEqual(rows[1], ApprovalDetailRow(label: "Konum", value: "Clinic"))
    }

    func testScheduleTitlesNameCreateAndDeleteInBothLanguages() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(ApprovalTitleKey(rawValue: "schedule_create"), .scheduleCreate)
        XCTAssertEqual(ApprovalTitleKey(rawValue: "schedule_delete"), .scheduleDelete)
        for (key, category, en, tr) in [
            (ApprovalTitleKey.scheduleCreate, ApprovalCategory.memory, "Should Max create a schedule?",
             "Max bir zamanlama oluştursun mu?"),
            (ApprovalTitleKey.scheduleDelete, ApprovalCategory.delete, "Should Max delete a schedule?",
             "Max bir zamanlamayı silsin mi?"),
        ] {
            XCTAssertEqual(approvalTitleText(
                key: key, args: ApprovalTitleArgs(), category: category, locale: english
            ), en)
            XCTAssertEqual(approvalTitleText(
                key: key, args: ApprovalTitleArgs(), category: category, locale: turkish
            ), tr)
        }
    }

    func testScheduleWhenRowsReadInWords() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let helsinki = TimeZone(identifier: "Europe/Helsinki")!
        let istanbul = TimeZone(identifier: "Europe/Istanbul")!
        var calendar = Calendar(identifier: .gregorian)
        calendar.firstWeekday = 2
        calendar.timeZone = helsinki
        func when(_ value: String, _ zone: TimeZone, _ locale: Locale) -> String {
            approvalScheduleWhenText(
                "\(value) · Europe/Helsinki", deviceTimeZone: zone, calendar: calendar, locale: locale
            )
        }
        XCTAssertEqual(
            when("0 9 * * *", helsinki, turkish),
            scheduleRecurrenceText(
                ScheduleRecurrence(repeats: .daily, hour: 9, minute: 0), calendar: calendar,
                locale: turkish
            )
        )
        XCTAssertTrue(when("0 9 * * *", helsinki, turkish).hasPrefix("Her gün"))
        XCTAssertTrue(when("0 9 * * *", istanbul, english).hasSuffix(" · Europe/Helsinki"))
        XCTAssertEqual(
            when("0 9 * * 1-5", helsinki, turkish),
            scheduleRecurrenceText(
                ScheduleRecurrence(repeats: .weekdays, hour: 9, minute: 0), calendar: calendar,
                locale: turkish
            )
        )
        XCTAssertEqual(
            when("0 9 * * 1", helsinki, english),
            scheduleRecurrenceText(
                ScheduleRecurrence(repeats: .weekly, hour: 9, minute: 0, weekdays: [1]),
                calendar: calendar, locale: english
            )
        )
        XCTAssertEqual(
            when("0 9 15 * *", helsinki, english),
            scheduleRecurrenceText(
                ScheduleRecurrence(repeats: .monthly, hour: 9, minute: 0, dayOfMonth: 15),
                calendar: calendar, locale: english
            )
        )
        XCTAssertEqual(when("*/30 * * * *", helsinki, english), "*/30 * * * *")
    }

    func testScheduleOneOffAndRowsLocalize() {
        let helsinki = TimeZone(identifier: "Europe/Helsinki")!
        let istanbul = TimeZone(identifier: "Europe/Istanbul")!
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = helsinki
        let once = approvalScheduleWhenText(
            "2026-12-17 15:00 · Europe/Helsinki", deviceTimeZone: istanbul, calendar: calendar,
            locale: Locale(identifier: "en_US")
        )
        XCTAssertTrue(once.contains("17 Dec 2026") && once.hasSuffix(" · Europe/Helsinki"))
        XCTAssertFalse(
            approvalScheduleWhenText(
                "2026-12-17 15:00 · Europe/Helsinki", deviceTimeZone: helsinki,
                calendar: calendar, locale: Locale(identifier: "en_US")
            ).contains("Europe/Helsinki")
        )
        let rows = approvalDetailRows(
            [
                ApprovalDetail(label: "Needs desktop", value: "false"),
                ApprovalDetail(label: "When", value: "0 9 * * * · Europe/Helsinki"),
            ],
            locale: Locale(identifier: "tr")
        )
        XCTAssertEqual(rows[0].label, "Masaüstü gerekiyor")
        XCTAssertEqual(rows[1].label, "Ne zaman")
        XCTAssertTrue(rows[1].value.hasPrefix("Her gün"))
    }

    func testBundleIDsReadAsAppNames() {
        XCTAssertEqual(displayName(forBundleID: "com.apple.Safari"), "Safari")
        XCTAssertEqual(displayName(forBundleID: "com.apple.mail"), "Mail")
        XCTAssertEqual(displayName(forBundleID: "com.microsoft.VSCode"), "VSCode")
        XCTAssertEqual(displayName(forBundleID: "Safari"), "Safari")
        XCTAssertEqual(displayName(forBundleID: ""), "")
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

    func testCategoryLabels() {
        XCTAssertEqual(
            ApprovalCategory.webBrowsing.label,
            String(localized: "Web browsing", table: "PermissionPolicy", bundle: .module)
        )
        XCTAssertEqual(
            ApprovalCategory.desktopControl.label,
            String(localized: "Mac control", table: "PermissionPolicy", bundle: .module)
        )
        XCTAssertEqual(ApprovalCategory.memory.label, String(localized: "Memory", table: "Shared", bundle: .module))
        XCTAssertEqual(ApprovalCategory.payment.label, String(localized: "Payment", table: "API", bundle: .module))
        XCTAssertEqual(ApprovalCategory.send.label, String(localized: "Send", table: "Shared", bundle: .module))
        XCTAssertEqual(ApprovalCategory.delete.label, String(localized: "Delete", table: "Shared", bundle: .module))
        XCTAssertEqual(
            ApprovalCategory.systemSettings.label,
            String(localized: "System settings", table: "PermissionPolicy", bundle: .module)
        )
        XCTAssertEqual(
            ApprovalCategory.unknown(raw: "teleport").label,
            String(localized: "Unknown", table: "Shared", bundle: .module)
        )
    }

    /// The category labels' English copy, resolved from the catalog in
    /// en_US: the labels above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testCategoryLabelsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Web browsing", table: "PermissionPolicy"), "Web browsing")
        XCTAssertEqual(englishString("Mac control", table: "PermissionPolicy"), "Mac control")
        XCTAssertEqual(englishString("Memory", table: "Shared"), "Memory")
        XCTAssertEqual(englishString("Payment", table: "API"), "Payment")
        XCTAssertEqual(englishString("Send", table: "Shared"), "Send")
        XCTAssertEqual(englishString("Delete", table: "Shared"), "Delete")
        XCTAssertEqual(englishString("System settings", table: "PermissionPolicy"), "System settings")
        XCTAssertEqual(englishString("Unknown", table: "Shared"), "Unknown")
    }

    /// The new category labels' Turkish copy, resolved from the catalog:
    /// the words `docs/permissions.md` gives the permission rows.
    func testCategoryLabelsInTurkish() {
        let turkish = Locale(identifier: "tr")
        func string(_ key: String.LocalizationValue, table: String) -> String {
            String(localized: LocalizedStringResource(key, table: table, locale: turkish, bundle: .module))
        }
        XCTAssertEqual(string("Web browsing", table: "PermissionPolicy"), "Web’de gezinme")
        XCTAssertEqual(string("Mac control", table: "PermissionPolicy"), "Mac’i kontrol etme")
        XCTAssertEqual(string("Category", table: "Shared"), "Kategori")
    }

    /// The status texts' English copy, pinned in en_US.
    func testStatusTextsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Pending", table: "Approvals"), "Pending")
        XCTAssertEqual(englishString("Allowed", table: "Shared"), "Allowed")
        XCTAssertEqual(englishString("Denied", table: "Shared"), "Denied")
        XCTAssertEqual(englishString("Expired", table: "Shared"), "Expired")
    }
}
