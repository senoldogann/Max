import Foundation
import XCTest
@testable import MaxKit

/// Task 393: a step refused before any card shows in the chat where
/// it was refused, and on the activity row of a run the app did not
/// watch. The engine sends closed codes and card keys (task 387);
/// the words are the catalog's, in English and Turkish.
final class StepRefusalTests: XCTestCase {

    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")

    private func decodeEvent(_ json: String) throws -> RunEvent {
        try JSONDecoder().decode(RunEvent.self, from: Data(json.utf8))
    }

    // MARK: - Decoding the event

    func testStepRefusedEventDecodes() throws {
        let event = try decodeEvent(
            #"{"type":"step_refused","tool":"browser_act","reason":"blocked_by_policy","categories":["web_browsing","payment"],"title_key":"browser_open_site","title_args":{"site":"example.com","app":"","control":"","goal":"","file":""}}"#
        )
        XCTAssertEqual(
            event,
            .stepRefused(
                StepRefusedEvent(
                    tool: "browser_act",
                    refusal: StepRefusal(
                        reason: .blockedByPolicy,
                        categories: [.webBrowsing, .payment],
                        titleKey: .browserOpenSite,
                        titleArgs: ApprovalTitleArgs(site: "example.com")
                    )
                )
            )
        )
        XCTAssertFalse(event.isTerminal)
    }

    /// A reason, category or title kind from a newer engine decodes
    /// openly instead of dropping the event, and the row words it
    /// with the generic line.
    func testUnknownReasonCategoryAndTitleKeyDecodeOpenly() throws {
        let event = try decodeEvent(
            #"{"type":"step_refused","tool":"teleport","reason":"a_value_from_the_future","categories":["teleport"],"title_key":"teleport_there","title_args":{}}"#
        )
        guard case .stepRefused(let refused) = event else {
            XCTFail("expected a refused step, got \(event)")
            return
        }
        XCTAssertEqual(refused.refusal.reason, .unknown("a_value_from_the_future"))
        XCTAssertTrue(refused.refusal.reason.isUnknown)
        XCTAssertEqual(refused.refusal.categories, [.unknown(raw: "teleport")])
        XCTAssertEqual(refused.refusal.titleKey, .unknown("teleport_there"))
        XCTAssertEqual(
            stepRefusalLineText(refused.refusal, locale: english),
            "This step — This step was refused"
        )
        XCTAssertEqual(
            stepRefusalLineText(refused.refusal, locale: turkish),
            "Bu adım — Bu adım reddedildi"
        )
    }

    /// The fields an older or leaner sender leaves out read as the
    /// generic step with no categories.
    func testStepRefusedEventWithoutOptionalFieldsDecodes() throws {
        let event = try decodeEvent(
            #"{"type":"step_refused","tool":"browser_act","reason":"owner_control"}"#
        )
        guard case .stepRefused(let refused) = event else {
            XCTFail("expected a refused step, got \(event)")
            return
        }
        XCTAssertEqual(
            refused.refusal,
            StepRefusal(reason: .ownerControl)
        )
    }

    // MARK: - Decoding the activity refusal

    private func activityItem(refusalJSON: String?) throws -> ActivityItem {
        let refusal = refusalJSON.map { #","refusal":\#($0)"# } ?? ""
        let json = """
            [{"id":"activity-1","conversation_id":"conversation-1","kind":"scheduled",
              "title":"Morning summary","title_kind":"prompt","detail":"Replied",
              "icon":"clock","time":"2026-12-15T08:30:00+00:00","state":"finished"\(refusal)}]
            """
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        return try XCTUnwrap(items.first)
    }

    func testActivityRefusalDecodes() throws {
        let item = try activityItem(
            refusalJSON: #"{"reason":"policy_unreadable","title_key":"memory_append","title_args":{"site":"","app":"","control":"","goal":"","file":"MEMORY.md"}}"#
        )
        XCTAssertEqual(
            item.refusal,
            StepRefusal(
                reason: .policyUnreadable,
                titleKey: .memoryAppend,
                titleArgs: ApprovalTitleArgs(file: "MEMORY.md")
            )
        )
        XCTAssertEqual(
            activityRefusalText(for: item, locale: english),
            "Appending to MEMORY.md — Stopped because your policy couldn’t be read"
        )
        XCTAssertEqual(
            activityRefusalText(for: item, locale: turkish),
            "MEMORY.md dosyasına ekleme yapma — Politikan okunamadığı için durduruldu"
        )
    }

    func testActivityRefusalAbsentAndNullDecodeAsNil() throws {
        for item in [try activityItem(refusalJSON: nil), try activityItem(refusalJSON: "null")] {
            XCTAssertNil(item.refusal)
            XCTAssertNil(activityRefusalText(for: item, locale: english))
        }
    }

    /// The activity wire carries no categories, so its policy line
    /// names none; the chat event's line names every category.
    func testBlockedLineNamesCategoriesOnlyWhenTheWireCarriesThem() throws {
        let item = try activityItem(
            refusalJSON: #"{"reason":"blocked_by_policy","title_key":"browser_open_site","title_args":{"site":"example.com"}}"#
        )
        XCTAssertEqual(
            activityRefusalText(for: item, locale: english),
            "Opening the site example.com — Blocked by your policy"
        )
        let chatRefusal = StepRefusal(
            reason: .blockedByPolicy,
            categories: [.webBrowsing, .payment],
            titleKey: .browserOpenSite,
            titleArgs: ApprovalTitleArgs(site: "example.com")
        )
        XCTAssertEqual(
            stepRefusalLineText(chatRefusal, locale: english),
            "Opening the site example.com — Blocked by your policy (Web browsing · Payment)"
        )
        XCTAssertEqual(
            stepRefusalLineText(chatRefusal, locale: turkish),
            "example.com sitesini açma — Politikanda engelli (Web’de gezinme · Ödeme)"
        )
    }

    // MARK: - The words for every reason

    func testEveryReasonWordsItsLineInEnglishAndTurkish() {
        let step = ApprovalTitleArgs(site: "example.com")
        let lines: [(StepRefusalReason, String, String)] = [
            (
                .policyUnreadable,
                "Opening the site example.com — Stopped because your policy couldn’t be read",
                "example.com sitesini açma — Politikan okunamadığı için durduruldu"
            ),
            (
                .ownerControl,
                "Opening the site example.com — Stopped because you had control of the live view",
                "example.com sitesini açma — Canlı görünümün kontrolü sende olduğu için durduruldu"
            ),
            (
                .hardDenied,
                "Opening the site example.com — Max never allows this",
                "example.com sitesini açma — Max buna hiç izin vermiyor"
            ),
            (
                .unshowable,
                "Opening the site example.com — Stopped because it couldn’t be shown safely on a card",
                "example.com sitesini açma — Kartta güvenle gösterilemediği için durduruldu"
            ),
        ]
        for (reason, expectedEnglish, expectedTurkish) in lines {
            let refusal = StepRefusal(
                reason: reason, titleKey: .browserOpenSite, titleArgs: step
            )
            XCTAssertEqual(stepRefusalLineText(refusal, locale: english), expectedEnglish)
            XCTAssertEqual(stepRefusalLineText(refusal, locale: turkish), expectedTurkish)
        }
    }

    /// The title names the step from the card's title kind and
    /// arguments; the control and goal arguments are never named,
    /// even if they arrive filled.
    func testTitleNamesTheStepAndNeverTheControlOrGoal() {
        let control = StepRefusal(
            reason: .hardDenied,
            titleKey: .browserUseControl,
            titleArgs: ApprovalTitleArgs(site: "example.com", control: "Pay now")
        )
        XCTAssertEqual(
            stepRefusalTitleText(control, locale: english), "Acting on example.com"
        )
        let goal = StepRefusal(
            reason: .blockedByPolicy,
            titleKey: .goalUpdate,
            titleArgs: ApprovalTitleArgs(goal: "Run a marathon")
        )
        XCTAssertEqual(
            stepRefusalTitleText(goal, locale: english), "Updating this goal’s progress"
        )
        XCTAssertEqual(
            stepRefusalTitleText(goal, locale: turkish),
            "Bu hedefin ilerlemesini güncelleme"
        )
        let app = StepRefusal(
            reason: .ownerControl,
            titleKey: .desktopControlApp,
            titleArgs: ApprovalTitleArgs(app: "com.apple.Safari")
        )
        XCTAssertEqual(stepRefusalTitleText(app, locale: english), "Controlling Safari")
    }

    /// A refused calendar or reminder write names the step without the
    /// item's title, which is owner text. Found merging main's step
    /// refusals (task 387) into the calendar writes (task 441): the
    /// title switch had no calendar case, so MaxKit did not compile.
    func testCalendarWritesNameTheStepWithoutTheItem() {
        let event = StepRefusal(
            reason: .blockedByPolicy,
            titleKey: .calendarCreateEvent,
            titleArgs: ApprovalTitleArgs(control: "Dentist")
        )
        XCTAssertEqual(
            stepRefusalTitleText(event, locale: english), "Adding an event to your calendar"
        )
        XCTAssertEqual(
            stepRefusalTitleText(event, locale: turkish), "Takvimine etkinlik ekleme"
        )
        let reminder = StepRefusal(
            reason: .blockedByPolicy,
            titleKey: .calendarCreateReminder,
            titleArgs: ApprovalTitleArgs(control: "Buy milk")
        )
        XCTAssertEqual(stepRefusalTitleText(reminder, locale: english), "Adding a reminder")
        XCTAssertEqual(stepRefusalTitleText(reminder, locale: turkish), "Anımsatıcı ekleme")
    }

    func testScheduleWritesNameTheAction() {
        let create = StepRefusal(
            reason: .blockedByPolicy, titleKey: .scheduleCreate, titleArgs: ApprovalTitleArgs()
        )
        XCTAssertEqual(stepRefusalTitleText(create, locale: english), "Creating a schedule")
        XCTAssertEqual(stepRefusalTitleText(create, locale: turkish), "Zamanlama oluşturma")
        let delete = StepRefusal(
            reason: .blockedByPolicy, titleKey: .scheduleDelete, titleArgs: ApprovalTitleArgs()
        )
        XCTAssertEqual(stepRefusalTitleText(delete, locale: english), "Deleting a schedule")
        XCTAssertEqual(stepRefusalTitleText(delete, locale: turkish), "Zamanlama silme")
    }


    /// Task 806: a generic title names the action from the tool's
    /// activity label instead of "This step"; a tool with no label
    /// falls back to its name; with neither, the generic words stay.
    func testGenericTitleNamesTheActionFromTheTool() {
        let refusal = StepRefusal(reason: .unshowable)
        XCTAssertEqual(
            stepRefusalLineText(refusal, tool: "schedule_create", locale: english),
            "Updating your goals stopped — Stopped because it couldn’t be shown safely on a card"
        )
        XCTAssertEqual(
            stepRefusalTitleText(refusal, tool: "mcp__max__browser_tabs", locale: turkish),
            "Web’de gezinme durduruldu"
        )
        XCTAssertEqual(
            stepRefusalTitleText(refusal, tool: "teleport", locale: english),
            "teleport stopped"
        )
        XCTAssertEqual(
            stepRefusalTitleText(refusal, actionKind: .usedMac, locale: english),
            "Using your Mac stopped"
        )
        XCTAssertEqual(stepRefusalTitleText(refusal, locale: english), "This step")
    }

    // MARK: - The chat row

    private func refusedEvent(
        reason: StepRefusalReason = .blockedByPolicy,
        categories: [ApprovalCategory] = [.payment]
    ) -> RunEvent {
        .stepRefused(
            StepRefusedEvent(
                tool: "browser_act",
                refusal: StepRefusal(
                    reason: reason,
                    categories: categories,
                    titleKey: .browserOpenSite,
                    titleArgs: ApprovalTitleArgs(site: "example.com")
                )
            )
        )
    }

    func testRefusedStepLandsWhereItWasRefused() {
        let start = startingRun(with: "Pay the bill", at: .now, in: .idle(messages: []))
        let refused = applying(refusedEvent(), at: .now, to: start)
        let owner = start.messages[0].id
        XCTAssertEqual(refused.refusedSteps.count, 1)
        XCTAssertEqual(refused.refusedSteps.first?.afterMessageID, owner)
        XCTAssertEqual(
            chatTimelineRows(refused).map(\.id),
            [.message(owner), .refusedStep(refused.refusedSteps[0].id)]
        )
        XCTAssertFalse(showsChatEmptyState(refused))
    }

    /// Equal adjacent rows collapse; a different refusal beside it,
    /// and the same refusal again under a later message, are their
    /// own rows.
    func testEqualAdjacentRefusedRowsCollapse() {
        var transcript = startingRun(with: "Pay the bill", at: .now, in: .idle(messages: []))
        transcript = applying(refusedEvent(), at: .now, to: transcript)
        transcript = applying(refusedEvent(), at: .now, to: transcript)
        XCTAssertEqual(transcript.refusedSteps.count, 1)

        transcript = applying(
            refusedEvent(reason: .ownerControl, categories: []), at: .now, to: transcript
        )
        XCTAssertEqual(transcript.refusedSteps.count, 2)

        transcript = applying(.done, at: .now, to: transcript)
        transcript = startingRun(with: "Try again", at: .now, in: transcript)
        transcript = applying(
            refusedEvent(reason: .ownerControl, categories: []), at: .now, to: transcript
        )
        XCTAssertEqual(transcript.refusedSteps.count, 3)
        XCTAssertNotEqual(
            transcript.refusedSteps[1].afterMessageID,
            transcript.refusedSteps[2].afterMessageID
        )
    }
}
