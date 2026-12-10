import Foundation
import XCTest
@testable import MaxKit

final class ToolActivityTests: XCTestCase {
    func testOpeningShowsOnlyTheHost() {
        let json = #"{"url":"https://Example.com:8443/path/private?q=secret#note"}"#
        XCTAssertEqual(
            toolActivity(name: "browser_navigate", argumentsJSON: json)?.title,
            "Opening example.com"
        )
        XCTAssertEqual(
            toolActivity(name: "browser_navigate", argumentsJSON: #"{"url":42}"#)?.title,
            "Opening a page"
        )
    }

    func testBrowserClickShowsAnExplicitLabelButNeverInputOrRefs() {
        let named = #"{"steps":[{"action":"click","name":"Sign in","ref":"e4"}]}"#
        XCTAssertEqual(
            toolActivity(name: "browser_act", argumentsJSON: named)?.title,
            "Clicking “Sign in”"
        )
        let unnamed = #"{"steps":[{"action":"click","ref":"e4"},{"action":"type","text":"private"}]}"#
        let activity = toolActivity(name: "browser_act", argumentsJSON: unnamed)
        XCTAssertEqual(activity?.title, "Working in the browser")
        XCTAssertEqual(activity?.stepCount, 2)
        XCTAssertEqual(activity?.detail, "2 steps")
        XCTAssertEqual(
            toolActivity(name: "browser_look", argumentsJSON: "invalid")?.title, "Reading the page"
        )
    }

    func testDesktopFocusNamesTheAppAndOtherArgumentsAreIgnored() {
        let focus = #"{"steps":[{"action":"focus","app":"TextEdit"}]}"#
        XCTAssertEqual(toolActivity(name: "desktop_act", argumentsJSON: focus)?.title, "Using TextEdit")
        let lookup = #"{"app":"com.apple.TextEdit"}"#
        XCTAssertEqual(toolActivity(name: "desktop_look", argumentsJSON: lookup)?.title, "Using TextEdit")
        let typing = #"{"steps":[{"action":"type","ref":"a1","text":"private"}]}"#
        XCTAssertEqual(toolActivity(name: "desktop_act", argumentsJSON: typing)?.title, "Using the Mac")
        XCTAssertNil(toolActivity(name: "shell", argumentsJSON: focus))
    }

    func testLabelsDoNotIncludeControlCharactersAndStayShort() throws {
        let json = #"{"steps":[{"action":"click","name":"Sign\n\u202Ein"}]}"#
        XCTAssertEqual(toolActivity(name: "browser_act", argumentsJSON: json)?.title, "Clicking “Sign in”")
        let long = String(repeating: "a", count: 160)
        let activity = try XCTUnwrap(toolActivity(
            name: "desktop_look", argumentsJSON: "{\"app\":\"\(long)\"}"
        ))
        XCTAssertLessThan(activity.title.count, 90)
    }

    func testTranscriptCountsRecognizedStepsOnceAndResetsOnNextRun() {
        let date = Date(timeIntervalSince1970: 1_000)
        var transcript = startingRun(with: "Find it", at: date, in: .idle(messages: []))
        let actions = RunEvent.toolCall(
            id: "action", name: "browser_act",
            argumentsJSON: #"{"steps":[{"action":"scroll"},{"action":"click","ref":"e2"}]}"#
        )
        let events: [RunEvent] = [
            .toolCall(id: "read", name: "browser_look", argumentsJSON: nil),
            actions, actions,
            .toolCall(id: "misc", name: "unknown", argumentsJSON: nil),
            .textDelta("Found it."),
        ]
        for event in events {
            transcript = applying(event, at: date, to: transcript)
        }
        XCTAssertEqual(transcript.activities.map(\.id), ["read", "action"])
        XCTAssertNil(toolActivitySummary(transcript.activities, isRunning: transcript.isRunning))
        XCTAssertEqual(transcript.messages.last?.text, "Found it.")
        let done = applying(.done, at: date, to: transcript)
        XCTAssertEqual(toolActivitySummary(done.activities, isRunning: done.isRunning), "Used the browser · 3 steps")
        let ended = applying(.error(code: .transient, message: "stopped"), at: date, to: transcript)
        XCTAssertEqual(toolActivitySummary(ended.activities, isRunning: ended.isRunning), "Used the browser · 3 steps")
        let next = startingRun(with: "Another thing", at: date, in: done)
        XCTAssertTrue(next.activities.isEmpty)
    }
}
