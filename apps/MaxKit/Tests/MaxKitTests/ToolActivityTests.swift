import Foundation
import XCTest
@testable import MaxKit

final class ToolActivityTests: XCTestCase {
    func testOpeningShowsOnlyTheHost() {
        let json = #"{"url":"https://Example.com:8443/path/private?q=secret#note"}"#
        XCTAssertEqual(
            toolActivity(name: "browser_navigate", argumentsJSON: json)?.title,
            String(localized: "Opening \("example.com")", bundle: .module)
        )
        XCTAssertEqual(
            toolActivity(name: "browser_navigate", argumentsJSON: #"{"url":42}"#)?.title,
            String(localized: "Opening a page", bundle: .module)
        )
    }

    func testBrowserClickShowsAnExplicitLabelButNeverInputOrRefs() {
        let named = #"{"steps":[{"action":"click","name":"Sign in","ref":"e4"}]}"#
        XCTAssertEqual(
            toolActivity(name: "browser_act", argumentsJSON: named)?.title,
            String(localized: "Clicking “\("Sign in")”", bundle: .module)
        )
        let unnamed = #"{"steps":[{"action":"click","ref":"e4"},{"action":"type","text":"private"}]}"#
        let activity = toolActivity(name: "browser_act", argumentsJSON: unnamed)
        XCTAssertEqual(activity?.title, String(localized: "Working in the browser", bundle: .module))
        XCTAssertEqual(activity?.stepCount, 2)
        XCTAssertEqual(activity?.detail, String(localized: "\(2) steps", bundle: .module))
        XCTAssertEqual(
            toolActivity(name: "browser_look", argumentsJSON: "invalid")?.title,
            String(localized: "Reading the page", bundle: .module)
        )
    }

    func testDesktopFocusNamesTheAppAndOtherArgumentsAreIgnored() {
        let focus = #"{"steps":[{"action":"focus","app":"TextEdit"}]}"#
        XCTAssertEqual(
            toolActivity(name: "desktop_act", argumentsJSON: focus)?.title,
            String(localized: "Using \("TextEdit")", bundle: .module)
        )
        let lookup = #"{"app":"com.apple.TextEdit"}"#
        XCTAssertEqual(
            toolActivity(name: "desktop_look", argumentsJSON: lookup)?.title,
            String(localized: "Using \("TextEdit")", bundle: .module)
        )
        let typing = #"{"steps":[{"action":"type","ref":"a1","text":"private"}]}"#
        XCTAssertEqual(
            toolActivity(name: "desktop_act", argumentsJSON: typing)?.title,
            String(localized: "Using the Mac", bundle: .module)
        )
        XCTAssertNil(toolActivity(name: "shell", argumentsJSON: focus))
    }

    func testLabelsDoNotIncludeControlCharactersAndStayShort() throws {
        let json = #"{"steps":[{"action":"click","name":"Sign\n\u202Ein"}]}"#
        XCTAssertEqual(
            toolActivity(name: "browser_act", argumentsJSON: json)?.title,
            String(localized: "Clicking “\("Sign in")”", bundle: .module)
        )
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
        let expectedSummary =
            "\(String(localized: "Used the browser", bundle: .module)) · \(String(localized: "\(3) steps", bundle: .module))"
        XCTAssertEqual(toolActivitySummary(done.activities, isRunning: done.isRunning), expectedSummary)
        let ended = applying(.error(code: .transient, message: "stopped", detail: nil), at: date, to: transcript)
        XCTAssertEqual(toolActivitySummary(ended.activities, isRunning: ended.isRunning), expectedSummary)
        let next = startingRun(with: "Another thing", at: date, in: done)
        XCTAssertTrue(next.activities.isEmpty)
    }

    /// The tool captions' English copy, resolved from the catalog in
    /// en_US: the captions above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testToolCaptionsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Opening \("example.com")"), "Opening example.com")
        XCTAssertEqual(englishString("Opening a page"), "Opening a page")
        XCTAssertEqual(englishString("Clicking “\("Sign in")”"), "Clicking “Sign in”")
        XCTAssertEqual(englishString("Working in the browser"), "Working in the browser")
        XCTAssertEqual(englishString("\(1) steps"), "1 step")
        XCTAssertEqual(englishString("\(2) steps"), "2 steps")
        XCTAssertEqual(englishString("Reading the page"), "Reading the page")
        XCTAssertEqual(englishString("Using \("TextEdit")"), "Using TextEdit")
        XCTAssertEqual(englishString("Using the Mac"), "Using the Mac")
        XCTAssertEqual(englishString("Used the browser"), "Used the browser")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
