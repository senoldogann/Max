import Foundation
import XCTest

/// The same scripted scenarios and accessibility queries run on Mac and iPhone.
@MainActor
final class ChatCadenceUITests: XCTestCase {
    private static let ownerPrefix = "chat-owner-message-"
    private static let assistant = "chat-message-part"
    private static let browser = "live-browser-card"
    private static let approval = E2EHarness.ID.approvalCardTitle

    private struct Sample: Encodable {
        let scenario: String
        let firstFeedbackMilliseconds: Int
        let visibleRows: Int
        let visibleBubbles: Int
    }

    private struct AnchorSample: Encodable {
        let beforeY: Int
        let afterY: Int?
        let retained: Bool
    }

    private struct Report: Encodable {
        let schema = 1
        let platform: String
        var samples: [Sample] = []
        var scroll: AnchorSample?
    }

    func testMeasureScriptedCadence() async throws {
        try XCTSkipUnless(ProcessInfo.processInfo.environment["MAX_E2E_CADENCE"] == "1",
                         "Requires the isolated cadence phase")
        #if os(macOS)
            var report = Report(platform: "mac")
        #else
            var report = Report(platform: "ios")
        #endif
        defer {
            if let data = try? JSONEncoder().encode(report) {
                let attachment = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
                attachment.name = "chat-cadence"
                attachment.lifetime = .keepAlways
                add(attachment)
            }
        }

        let directory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: directory)
        E2EHarness.turnOnAskFirst(in: app)
        #if os(macOS)
            let hide = app.buttons[E2EHarness.ID.hideInspector].firstMatch
            if hide.exists { E2EHarness.activate(hide) }
        #endif
        let viewport = E2EHarness.element("chat-transcript-scroll", in: app)
        try check(viewport.waitForExistence(timeout: 20), "transcript not found")
        let stop = E2EHarness.element("chat-stop-reply", in: app)

        let short = try await sample("short", feedback: Self.assistant, in: app, viewport: viewport)
        report.samples.append(short)
        try checkEqual(short.visibleBubbles, 2, "short run needs one owner and one reply bubble")
        try check(stop.waitForNonExistence(timeout: 20), "short reply did not end")

        report.samples.append(
            try await sample("browser", feedback: Self.browser, in: app, viewport: viewport)
        )
        try check(stop.waitForNonExistence(timeout: 20), "scripted browser reply did not end")
        report.samples.append(
            try await sample("approval", feedback: Self.approval, in: app, viewport: viewport)
        )
        try check(app.buttons[E2EHarness.ID.approvalCardDeny].exists, "approval is not actionable")
        try check(stop.exists, "approval fixture is no longer waiting")

        let anchor = try olderAnchor(in: app, viewport: viewport)
        let before = try await positionAtRest(anchor, viewport: viewport)
        // Decide on the test engine, as if from another device, without
        // pulling the reading device off its chosen scroll position.
        try await CadenceApproval.denyOnlyPending(dataDirectory: directory)
        try check(stop.waitForNonExistence(timeout: 20), "approval reply did not end")
        let retained = visible(anchor, in: viewport)
        let after = retained ? Int((anchor.frame.midY - viewport.frame.minY).rounded()) : nil
        report.scroll = AnchorSample(beforeY: Int(before.rounded()), afterY: after, retained: retained)
        // This is a baseline: a lost anchor is reported, not made to pass
        // by scrolling back, nor turned into a flaky improvement gate.
        try checkEqual(report.samples.count, 3, "missing a scenario measurement")
    }

    private func sample(
        _ scenario: String, feedback: String, in app: XCUIApplication, viewport: XCUIElement
    ) async throws -> Sample {
        let field = E2EHarness.composer(in: app)
        try check(field.waitForExistence(timeout: 20), "composer not found")
        E2EHarness.activate(field)
        field.typeText("Fixture " + scenario)
        let send = app.buttons[E2EHarness.ID.send]
        try check(send.waitForExistence(timeout: 10), "send not found")
        let clock = ContinuousClock()
        let start = clock.now
        E2EHarness.activate(send)
        let target = E2EHarness.element(feedback, in: app)
        let deadline = start.advanced(by: .seconds(20))
        while !visible(target, in: viewport), clock.now < deadline {
            try await Task.sleep(for: .milliseconds(100))
        }
        try check(visible(target, in: viewport), "no visible feedback: \(feedback)")
        let elapsed = start.duration(to: clock.now).components
        let bubbles = ownerRows(in: app).filter { visible($0, in: viewport) }.count
            + visibleCount(Self.assistant, in: app, viewport: viewport)
        let special = [Self.browser, Self.approval, "chat-typing-row"].reduce(0) {
            $0 + visibleCount($1, in: app, viewport: viewport)
        }
        return Sample(
            scenario: scenario,
            firstFeedbackMilliseconds: Int(elapsed.seconds) * 1000
                + Int(elapsed.attoseconds / 1_000_000_000_000_000),
            visibleRows: bubbles + special, visibleBubbles: bubbles
        )
    }

    private func visible(_ row: XCUIElement, in viewport: XCUIElement) -> Bool {
        guard row.exists else { return false }
        let overlap = row.frame.intersection(viewport.frame)
        return !overlap.isNull && overlap.width > 0 && overlap.height >= 8
    }

    private func visibleCount(_ id: String, in app: XCUIApplication, viewport: XCUIElement) -> Int {
        app.descendants(matching: .any).matching(identifier: id).allElementsBoundByIndex
            .filter { visible($0, in: viewport) }.count
    }

    private func ownerRows(in app: XCUIApplication) -> [XCUIElement] {
        app.descendants(matching: .any)
            .matching(NSPredicate(format: "identifier BEGINSWITH %@", Self.ownerPrefix))
            .allElementsBoundByIndex
    }

    private func olderAnchor(in app: XCUIApplication, viewport: XCUIElement) throws -> XCUIElement {
        let end = E2EHarness.element("chat-jump-to-end", in: app)
        let newest = ownerRows(in: app).last?.identifier
        for attempt in 0..<6 {
            #if os(macOS)
                // Before measuring, try the other direction if the
                // platform's scroll convention kept us at the bottom.
                viewport.scroll(byDeltaX: 0, deltaY: attempt < 3 ? 520 : -520)
            #else
                viewport.swipeDown()
            #endif
            if end.exists, let row = ownerRows(in: app).first(where: {
                $0.identifier != newest && visible($0, in: viewport)
            }) {
                // Requery by identity, not by an index that can shift.
                return E2EHarness.element(row.identifier, in: app)
            }
        }
        throw FlowStopped(message: "could not establish an older visible row")
    }
}

@MainActor
private func positionAtRest(_ row: XCUIElement, viewport: XCUIElement) async throws -> CGFloat {
    let clock = ContinuousClock()
    let deadline = clock.now.advanced(by: .seconds(5))
    var previous: CGFloat?
    while clock.now < deadline {
        if row.exists, row.frame.intersects(viewport.frame) {
            let y = row.frame.midY - viewport.frame.minY
            if let previous, abs(previous - y) < 1 { return y }
            previous = y
        } else {
            previous = nil
        }
        try await Task.sleep(for: .milliseconds(150))
    }
    throw FlowStopped(message: "the older row never rested in the viewport")
}

private enum CadenceApproval {
    private struct Pending: Decodable { let id: String }

    @MainActor
    static func denyOnlyPending(dataDirectory: String) async throws {
        let tokenFile = URL(fileURLWithPath: dataDirectory).appendingPathComponent("local-device-token")
        let token = try String(contentsOf: tokenFile, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        func request(_ path: String, deny: Bool = false) async throws -> Data {
            var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent(path))
            request.timeoutInterval = 10
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
            if deny {
                request.httpMethod = "POST"
                request.httpBody = Data(#"{"allow":false}"#.utf8)
                request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            }
            let (data, response) = try await URLSession.shared.data(for: request)
            try check((response as? HTTPURLResponse)?.statusCode == 200, "test approval API failed")
            return data
        }
        let pending = try await request("v1/approvals")
        let rows = try JSONDecoder().decode([Pending].self, from: pending)
        try checkEqual(rows.count, 1, "expected exactly one scripted pending approval")
        let id = rows[0].id
        try check(id.range(of: "^[0-9a-fA-F-]{32,36}$", options: .regularExpression) != nil,
                  "test approval did not carry an ID")
        _ = try await request("v1/approvals/\(id)/decision", deny: true)
    }
}
