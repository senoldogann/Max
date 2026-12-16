import Foundation
import XCTest
@testable import MaxKit

/// Which approval kinds a notification may allow, which list rows show their
/// details first, and the stored-text detail labels (task 319).
final class ApprovalNotificationRuleTests: XCTestCase {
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
            .memoryAppend, .memoryEdit, .goalUpdate, .scheduleCreate, .scheduleDelete, .generic,
            .unknown("a_newer_kind"),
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
            .memoryAppend, .memoryEdit, .goalUpdate, .scheduleCreate, .scheduleDelete, .generic,
            .unknown("a_newer_kind"),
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
}
