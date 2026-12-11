import Foundation
import XCTest
@testable import MaxKit

final class ActivityTests: XCTestCase {

    // MARK: - Decoding

    func testAnEmptyFeedDecodes() throws {
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data("[]".utf8))
        XCTAssertTrue(items.isEmpty)
    }

    func testOneRowDecodes() throws {
        let items = try JSONDecoder().decode(
            [ActivityItem].self, from: Data(Self.oneRowJSON.utf8)
        )
        XCTAssertEqual(items.count, 1)
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.id, "7bb8202cb28c467f8fecab7b3c0eed37")
        XCTAssertEqual(item.conversationID, "bf38a1a31b234dbdac5a616ebfc84ab0")
        XCTAssertEqual(item.kind, .failed)
        XCTAssertEqual(item.title, "do the thing")
        XCTAssertEqual(item.titleKind, .prompt)
        XCTAssertEqual(item.detail, "provider is down")
        XCTAssertEqual(item.icon, .alert)
        XCTAssertEqual(item.state, .failed)
        XCTAssertNil(item.approvalSummary)
        XCTAssertEqual(item.time, try isoDate("2026-12-10T04:02:37.002134+00:00"))
        XCTAssertNil(item.approvalID)
    }

    func testWaitingRowDecodesItsStateAndSummary() throws {
        let json = Self.oneRowJSON
            .replacingOccurrences(of: "\"kind\": \"failed\"", with: "\"kind\": \"scheduled\"")
            .replacingOccurrences(of: "\"state\": \"failed\"", with: "\"state\": \"waiting\"")
            .replacingOccurrences(
                of: "\"icon\": \"alert\"",
                with: "\"icon\": \"clock\", \"approval_id\": \"ap-1\", \"approval_summary\": \"Send: \\\"click\\\", host \\\"mail.example\\\"\""
            )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.kind, .scheduled)
        XCTAssertEqual(item.state, .waiting)
        XCTAssertEqual(item.icon, .clock)
        XCTAssertEqual(item.approvalID, "ap-1")
        XCTAssertEqual(item.approvalSummary, "Send: \"click\", host \"mail.example\"")
    }

    func testWaitingRowDecodesItsApprovalID() throws {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"icon\": \"alert\"",
            with: "\"icon\": \"alert\", \"approval_id\": \"ap-1\""
        )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.approvalID, "ap-1")
    }

    func testAnExplicitNullApprovalIDDecodesAsNil() throws {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"icon\": \"alert\"",
            with: "\"icon\": \"alert\", \"approval_id\": null"
        )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertNil(item.approvalID)
    }

    /// The feed JSON that a real maxd answered `GET /v1/activity?limit=3` with
    /// (a chat run with a tool call, a failed run and a recovered interrupted run).
    func testTheFeedOfARealMaxdDecodes() throws {
        let items = try JSONDecoder().decode(
            [ActivityItem].self, from: Data(Self.realFeedJSON.utf8)
        )
        XCTAssertEqual(items.map(\.kind), [.interrupted, .failed, .chat])
        XCTAssertEqual(items.map(\.icon), [.alert, .alert, .chat])
        XCTAssertEqual(items.map(\.state), [.interrupted, .failed, .finished])
        XCTAssertTrue(items.allSatisfy { $0.approvalSummary == nil })
        XCTAssertEqual(items.map(\.titleKind), [.restarted, .prompt, .prompt])
        XCTAssertEqual(
            items.map(\.title),
            ["Max restarted before this finished", "do the thing", "browse the news"]
        )
        XCTAssertEqual(
            items.map(\.detail),
            ["long task", "provider is down", "browser_navigate"]
        )
        XCTAssertEqual(items[0].id, "ddf5c5fe43cb445da65b82eb9590baf8")
        XCTAssertEqual(items[2].time, try isoDate("2026-12-10T04:02:36.828053+00:00"))
    }

    func testTheNewestRowComesFirst() throws {
        let items = try JSONDecoder().decode(
            [ActivityItem].self, from: Data(Self.realFeedJSON.utf8)
        )
        let times = items.map(\.time)
        XCTAssertEqual(times, times.sorted(by: >))
    }

    func testAnUnknownFieldIsIgnored() throws {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"icon\": \"alert\"",
            with: "\"icon\": \"alert\", \"extra\": 1"
        )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        XCTAssertEqual(items.count, 1)
    }

    func testAnUnknownKindFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"kind\": \"failed\"", with: "\"kind\": \"memory\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? ActivityMappingError, .unknownKind("memory"))
            XCTAssertEqual(
                (error as? ActivityMappingError)?.errorDescription,
                String(localized: "the activity feed returned an unknown kind: \("memory")", bundle: .module)
            )
        }
    }

    func testAnUnknownIconFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"icon\": \"alert\"", with: "\"icon\": \"sparkles\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? ActivityMappingError, .unknownIcon("sparkles"))
        }
    }

    func testAnUnknownStateFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"state\": \"failed\"", with: "\"state\": \"running\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? ActivityMappingError, .unknownState("running"))
            XCTAssertEqual(
                (error as? ActivityMappingError)?.errorDescription,
                String(localized: "the activity feed returned an unknown state: \("running")", bundle: .module)
            )
        }
    }

    func testAnUnreadableTimeFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "2026-12-10T04:02:37.002134+00:00", with: "yesterday"
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? ActivityMappingError, .invalidDate("yesterday"))
        }
    }

    // MARK: - Row style

    func testEachKindHasItsOwnIconAndTint() {
        XCTAssertEqual(
            activityRowStyle(for: .chat),
            ActivityRowStyle(icon: .chat, tint: .textPrimary, fill: .surfaceMuted, fillOpacity: 1)
        )
        XCTAssertEqual(
            activityRowStyle(for: .scheduled),
            ActivityRowStyle(icon: .clockThree, tint: .statusBlue, fill: .statusBlue, fillOpacity: 0.15)
        )
        let failed = ActivityRowStyle(icon: .alert, tint: .destructive, fill: .destructive, fillOpacity: 0.15)
        XCTAssertEqual(activityRowStyle(for: .interrupted), failed)
        XCTAssertEqual(activityRowStyle(for: .failed), failed)
    }

    // MARK: - Row detail text

    func testWaitingRowDetailFormatsTheLocalizedPrefix() {
        let item = Self.waitingItem(summary: "Send: \"click\", host \"mail.example\"")
        XCTAssertEqual(
            activityDetailText(for: item, locale: Locale(identifier: "tr")),
            "Onayını bekliyor: Send: \"click\", host \"mail.example\""
        )
        XCTAssertEqual(
            activityDetailText(for: item, locale: Locale(identifier: "en_US")),
            "Waiting for your approval: Send: \"click\", host \"mail.example\""
        )
    }

    func testFinishedRowDetailShowsTheEngineText() {
        let item = ActivityItem(
            id: "a", conversationID: "c", kind: .chat,
            title: "browse the news", titleKind: .prompt, detail: "browser_navigate, browser_act",
            icon: .chat, time: Date(timeIntervalSince1970: 0), approvalID: nil,
            state: .finished, approvalSummary: nil
        )
        XCTAssertEqual(
            activityDetailText(for: item, locale: Locale(identifier: "tr")),
            "browser_navigate, browser_act"
        )
    }

    func testAWaitingRowWithoutItsSummaryFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"state\": \"failed\"", with: "\"state\": \"waiting\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(
                error as? ActivityMappingError,
                .missingApprovalSummary("7bb8202cb28c467f8fecab7b3c0eed37")
            )
        }
    }

    // MARK: - Time text

    func testRelativeTimeText() throws {
        let now = try isoDate("2026-12-10T12:00:00+00:00")
        func text(_ time: String) throws -> String {
            try relativeTimeText(isoDate(time), now: now, calendar: calendar, locale: Locale(identifier: "en_US"))
        }

        XCTAssertEqual(try text("2026-12-10T11:59:30+00:00"), "just now")
        XCTAssertEqual(try text("2026-12-10T12:00:30+00:00"), "just now")
        XCTAssertEqual(try text("2026-12-10T11:55:00+00:00"), "5 min ago")
        XCTAssertEqual(try text("2026-12-10T11:01:00+00:00"), "59 min ago")
        XCTAssertEqual(try text("2026-12-10T09:05:00+00:00"), "Today 09:05")
        XCTAssertEqual(try text("2026-12-09T14:05:00+00:00"), "Yesterday 14:05")
        XCTAssertEqual(try text("2026-11-01T14:05:00+00:00"), "1 Nov 2026")
    }

    // MARK: - English copy

    /// The mapping errors' English copy, resolved from the catalog in
    /// en_US: the descriptions above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testMappingErrorDescriptionsAreEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("the activity feed returned an unknown kind: \("memory")"),
            "the activity feed returned an unknown kind: memory"
        )
        XCTAssertEqual(
            englishString("the activity feed returned an unknown icon: \("sparkles")"),
            "the activity feed returned an unknown icon: sparkles"
        )
        XCTAssertEqual(
            englishString("the activity feed returned an unknown state: \("running")"),
            "the activity feed returned an unknown state: running"
        )
        XCTAssertEqual(
            englishString("the activity feed returned an unknown title kind: \("named")"),
            "the activity feed returned an unknown title kind: named"
        )
        XCTAssertEqual(
            englishString(
                "the activity feed returned a waiting row without its approval summary: \("r1")"
            ),
            "the activity feed returned a waiting row without its approval summary: r1"
        )
        XCTAssertEqual(
            englishString("the activity feed returned an invalid time: \("yesterday")"),
            "the activity feed returned an invalid time: yesterday"
        )
        XCTAssertEqual(
            englishString("Opens the approval"),
            "Opens the approval"
        )
    }

    // MARK: - Integration

    /// A real maxd. Skipped unless both `MAX_INTEGRATION_URL` and
    /// `MAX_INTEGRATION_TOKEN` are set, so CI without an engine stays green.
    func testActivityAgainstRealMaxd() async throws {
        guard let urlString = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let url = URL(string: urlString),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        let client = MaxClient(
            baseURL: url, deviceToken: token, session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let items = try await client.listActivity(limit: 5)
        XCTAssertLessThanOrEqual(items.count, 5)
        XCTAssertEqual(items.map(\.time), items.map(\.time).sorted(by: >))
    }

    // MARK: - Helpers

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC") ?? TimeZone(secondsFromGMT: 0) ?? .gmt
        return calendar
    }

    private static let oneRowJSON = #"""
    [
      {
        "id": "7bb8202cb28c467f8fecab7b3c0eed37",
        "conversation_id": "bf38a1a31b234dbdac5a616ebfc84ab0",
        "kind": "failed",
        "title": "do the thing",
        "title_kind": "prompt",
        "detail": "provider is down",
        "icon": "alert",
        "state": "failed",
        "approval_summary": null,
        "time": "2026-12-10T04:02:37.002134+00:00"
      }
    ]
    """#

    /// A waiting row: a scheduled run whose approval is still pending.
    private static func waitingItem(summary: String?) -> ActivityItem {
        ActivityItem(
            id: "s",
            conversationID: "c",
            kind: .scheduled,
            title: "Check the inbox",
            titleKind: .prompt,
            detail: "Waiting for your approval: Send: \"click\", host \"mail.example\"",
            icon: .clock,
            time: Date(timeIntervalSince1970: 0),
            approvalID: "ap-1",
            state: .waiting,
            approvalSummary: summary
        )
    }

    private static let realFeedJSON = #"""
    [
      {
        "id": "ddf5c5fe43cb445da65b82eb9590baf8",
        "conversation_id": "466461c380cb4dac8b6999fe6ffb94a2",
        "kind": "interrupted",
        "title": "Max restarted before this finished",
        "title_kind": "restarted",
        "detail": "long task",
        "icon": "alert",
        "state": "interrupted",
        "approval_summary": null,
        "time": "2026-12-10T04:02:37.143561+00:00"
      },
      {
        "id": "7bb8202cb28c467f8fecab7b3c0eed37",
        "conversation_id": "bf38a1a31b234dbdac5a616ebfc84ab0",
        "kind": "failed",
        "title": "do the thing",
        "title_kind": "prompt",
        "detail": "provider is down",
        "icon": "alert",
        "state": "failed",
        "approval_summary": null,
        "time": "2026-12-10T04:02:37.002134+00:00"
      },
      {
        "id": "818b34eb74b94122b62704113ce0ae4f",
        "conversation_id": "004dda007f564fd59750d39756f7209a",
        "kind": "chat",
        "title": "browse the news",
        "title_kind": "prompt",
        "detail": "browser_navigate",
        "icon": "chat",
        "state": "finished",
        "approval_summary": null,
        "time": "2026-12-10T04:02:36.828053+00:00"
      }
    ]
    """#
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
