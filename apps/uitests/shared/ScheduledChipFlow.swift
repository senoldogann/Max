import Foundation
import XCTest

/// Task 860: the scheduled-run chip collapses, expands in place and opens its
/// schedule editor. Guarded by `MAX_E2E_SCHEDULED_CHIP=1` on a fresh maxd.
enum ScheduledChipFlow {
    private static let prompt = "Oulu → Mersin flight\nFriday 18 December, one stop.\nKeep it short."

    @MainActor
    static func run(in test: XCTestCase) async throws {
        try XCTSkipUnless(
            ProcessInfo.processInfo.environment["MAX_E2E_SCHEDULED_CHIP"] == "1",
            "MAX_E2E_SCHEDULED_CHIP is not 1; not the scheduled-chip phase."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let token = try String(
            contentsOf: URL(fileURLWithPath: dataDirectory)
                .appendingPathComponent("local-device-token"),
            encoding: .utf8
        ).trimmingCharacters(in: .whitespacesAndNewlines)
        func call(_ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> Any {
            var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent(path))
            request.httpMethod = method
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
            if let body {
                request.httpBody = try JSONSerialization.data(withJSONObject: body)
                request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            }
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard (200..<300).contains(status) else { throw NSError(domain: "ScheduledChipFlow", code: status) }
            return try JSONSerialization.jsonObject(with: data)
        }
        let runAt = ISO8601DateFormatter().string(from: Date().addingTimeInterval(3600))
        guard let schedule = try await call("POST", "v1/schedules", [
            "prompt": prompt, "kind": "once", "run_at": runAt, "timezone": "Etc/UTC",
            "approval_mode": "ask_risky", "provider": "scripted", "enabled": true,
        ]) as? [String: Any],
            let scheduleID = schedule["id"] as? String,
            let conversationID = schedule["conversation_id"] as? String
        else { return XCTFail("the schedule create answer carried no id") }
        _ = try await call("POST", "v1/schedules/\(scheduleID)/run")
        for _ in 0..<120 {
            let rows = (try await call(
                "GET", "v1/conversations/\(conversationID)/messages"
            )) as? [[String: Any]] ?? []
            if rows.contains(where: { $0["role"] as? String == "assistant" }) { break }
            try await Task.sleep(for: .milliseconds(250))
        }
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 20), "composer did not appear")
        #if os(macOS)
            E2EHarness.openRailDestination("schedules", in: app)
        #else
            let opener = app.buttons[E2EHarness.ID.openProfile].firstMatch
            XCTAssertTrue(opener.waitForExistence(timeout: 20), "profile opener missing")
            E2EHarness.activate(opener)
            let menu = app.buttons[E2EHarness.ID.openProfileMenuItem].firstMatch
            if menu.waitForExistence(timeout: 3) { E2EHarness.activate(menu) }
            let segment = app.buttons["profile-segment-schedules"].firstMatch
            XCTAssertTrue(segment.waitForExistence(timeout: 10), "schedules segment missing")
            E2EHarness.activate(segment)
        #endif
        let row = E2EHarness.element("schedule-row-\(scheduleID)", in: app)
        XCTAssertTrue(row.waitForExistence(timeout: 15), "schedule row missing\n\(app.debugDescription)")
        E2EHarness.activate(row)
        let openChat = E2EHarness.element("schedule-open-chat", in: app)
        XCTAssertTrue(openChat.waitForExistence(timeout: 10), "schedule editor has no open-chat button")
        E2EHarness.activate(openChat)
        let toggle = E2EHarness.element("chat-scheduled-event-toggle", in: app)
        XCTAssertTrue(toggle.waitForExistence(timeout: 15), "scheduled chip missing\n\(app.debugDescription)")
        let promptView = E2EHarness.element("chat-scheduled-event-prompt", in: app)
        XCTAssertFalse(promptView.exists, "the chip started expanded")
        attach(app.screenshot(), name: "scheduled-chip-collapsed", to: test)
        E2EHarness.activate(toggle)
        XCTAssertTrue(promptView.waitForExistence(timeout: 5), "the chip did not expand")
        let promptText = promptView.label + " " + ((promptView.value as? String) ?? "")
        XCTAssertTrue(promptText.contains("Oulu → Mersin"), "the full prompt is missing")
        attach(app.screenshot(), name: "scheduled-chip-expanded", to: test)
        let open = E2EHarness.element("chat-scheduled-event-open", in: app)
        XCTAssertTrue(open.waitForExistence(timeout: 5), "Open schedule is missing")
        E2EHarness.activate(open)
        XCTAssertTrue(
            E2EHarness.element("schedule-editor-prompt", in: app).waitForExistence(timeout: 15),
            "the schedule editor did not open"
        )
    }

    @MainActor
    private static func attach(_ screenshot: XCUIScreenshot, name: String, to test: XCTestCase) {
        let attachment = XCTAttachment(screenshot: screenshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        test.add(attachment)
    }
}
