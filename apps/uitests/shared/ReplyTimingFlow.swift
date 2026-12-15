import Foundation
import XCTest
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// Separate, opt-in measurement: the production app supplies no new instrumentation.
@MainActor
enum ReplyTimingFlow {
    static let partID = "chat-message-part"
    static let fixtureHost = "fixture.invalid"
    static let jumpID = "chat-jump-to-end"

    static func run() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let json = env["MAX_REPLY_TIMING_MANIFEST"] else {
            throw XCTSkip("reply-timing phase is not enabled")
        }
        let fixture = try JSONDecoder().decode(ReplyTimingFixture.self, from: Data(json.utf8))
        let dataDirectory = try E2EHarness.requireDataDirectory()
        #if os(macOS)
        let platform = "mac"
        let reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let contentSize = "mac-system"
        #else
        let platform = "ios"
        let reduceMotion = UIAccessibility.isReduceMotionEnabled
        let typeSize = UIApplication.shared.preferredContentSizeCategory
        let contentSize = typeSize.rawValue
        guard typeSize == .large else { throw Failure.nonstandardTypeSize(contentSize) }
        #endif
        guard reduceMotion == fixture.reduceMotion else {
            throw Failure.wrongReduceMotion(expected: fixture.reduceMotion, actual: reduceMotion)
        }
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let window = app.windows.firstMatch
        let size = window.frame.size
        guard size.width > 0, size.height > 0 else { throw Failure.noWindow }
        let engine = try ReplyTimingEngine(dataDirectory: dataDirectory)
        for sample in fixture.samples {
            try open(sample, in: app)
            let composer = E2EHarness.composer(in: app)
            XCTAssertTrue(composer.waitForExistence(timeout: 20), "composer missing")
            E2EHarness.activate(composer)
            composer.typeText(E2EHarness.outgoingText)
            let composerCenterX = composer.frame.midX
            let transcript = try transcript(in: app, composer: composer)
            if sample.mode == "above" {
                try scrollUp(in: app, transcript: transcript)
            }
            let anchor = sample.mode == "above" ? try readingAnchor(in: app, transcript: transcript) : nil
            let send = app.buttons[E2EHarness.ID.send].firstMatch
            XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
            let current = window.frame.size
            guard current == size else { throw Failure.windowChanged }
            var metrics = ReplyTimingMetrics(
                platform: platform, destination: env["MAX_REPLY_TIMING_DESTINATION"] ?? "unknown",
                scenario: fixture.scenario, mode: sample.mode, repetition: sample.repetition,
                reduceMotion: reduceMotion, contentSize: contentSize,
                windowWidth: Double(size.width), windowHeight: Double(size.height),
                viewportWidthAtSend: Double(transcript.frame.width),
                viewportHeightAtSend: Double(transcript.frame.height),
                commit: env["MAX_REPLY_TIMING_COMMIT"] ?? "unknown", sentAt: Date()
            )
            do {
                try await measure(
                    fixture: fixture, sample: sample, app: app,
                    composerCenterX: composerCenterX, anchor: anchor, send: send,
                    engine: engine, metrics: &metrics
                )
            } catch {
                metrics.finishReason = String(describing: error)
                try metrics.attach()
                throw error
            }
            try metrics.attach()
        }
    }

    private static func open(_ sample: ReplyTimingFixture.Sample, in app: XCUIApplication) throws {
        let ownHistory = partQuery(app).matching(labelContains(sample.historyKey + "-ROW-12")).firstMatch
        if ownHistory.waitForExistence(timeout: 2) { return }
        #if os(macOS)
        let pill = app.buttons["mac-chats-pill"].firstMatch
        XCTAssertTrue(pill.waitForExistence(timeout: 15), "Chats panel button missing")
        E2EHarness.activate(pill)
        let search = app.textFields["chats-panel-search"].firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10), "Chats search missing")
        E2EHarness.activate(search)
        app.typeKey("a", modifierFlags: .command)
        search.typeText(sample.title)
        let row = app.buttons["chats-panel-row-\(sample.chatID)"].firstMatch
        #else
        E2EHarness.openDrawer(in: app)
        // The iPhone drawer does not expose a chat row ID. This is a fixed
        // synthetic conversation key, not an assertion on localized UI copy.
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", sample.title + "."))
            .firstMatch
        if !row.exists {
            let drawer = app.scrollViews.firstMatch
            for _ in 0..<4 where !row.exists { drawer.swipeUp() }
        }
        #endif
        guard row.waitForExistence(timeout: 10) else { throw Failure.seededChatMissing }
        E2EHarness.activate(row)
        guard ownHistory.waitForExistence(timeout: 20) else { throw Failure.seededChatMissing }
    }

    private static func transcript(in app: XCUIApplication, composer: XCUIElement) throws -> XCUIElement {
        let composerFrame = composer.frame
        let scroll = app.scrollViews.allElementsBoundByIndex.filter {
            $0.frame.width > 100 && $0.frame.minX <= composerFrame.midX && $0.frame.maxX >= composerFrame.midX
        }.max { $0.frame.height < $1.frame.height }
        guard let scroll, scroll.exists else { throw Failure.transcriptMissing }
        return scroll
    }

    private static func scrollUp(in app: XCUIApplication, transcript: XCUIElement) throws {
        let jump = E2EHarness.element(jumpID, in: app)
        for _ in 0..<4 where !jump.exists {
            #if os(macOS)
            transcript.scroll(byDeltaX: 0, deltaY: 400)
            #else
            transcript.swipeDown()
            #endif
        }
        guard jump.waitForExistence(timeout: 3) else { throw Failure.scrolledUpStateMissing }
    }

    private static func readingAnchor(
        in app: XCUIApplication, transcript: XCUIElement
    ) throws -> (key: String, top: CGFloat) {
        let viewport = transcript.frame
        let candidates = try TranscriptSnapshot(app: app, composerCenterX: viewport.midX).parts
            .filter { $0.label.contains("CADENCE-") && isVisible($0.frame, in: viewport) }
        guard let row = candidates.min(by: {
            abs($0.frame.midY - viewport.midY) < abs($1.frame.midY - viewport.midY)
        }) else { throw Failure.readingAnchorMissing }
        let label = row.label
        guard let key = label.range(of: #"CADENCE-\d\d-ROW-\d\d"#, options: .regularExpression)
        else { throw Failure.readingAnchorMissing }
        return (String(label[key]), row.frame.minY)
    }

    static func partQuery(_ app: XCUIApplication) -> XCUIElementQuery {
        app.descendants(matching: .any).matching(identifier: partID)
    }

    static func labelContains(_ text: String) -> NSPredicate {
        NSPredicate(format: "label CONTAINS %@", text)
    }

    static func isVisible(_ frame: CGRect, in viewport: CGRect) -> Bool {
        !frame.isEmpty && !frame.isNull && frame.intersects(viewport)
    }

    enum Failure: Error {
        case wrongReduceMotion(expected: Bool, actual: Bool)
        case nonstandardTypeSize(String)
        case noWindow
        case windowChanged
        case seededChatMissing
        case transcriptMissing
        case scrolledUpStateMissing
        case readingAnchorMissing
        case noCompletedReplyInFixture
        case noObservableReplyAfterJump
    }
}
