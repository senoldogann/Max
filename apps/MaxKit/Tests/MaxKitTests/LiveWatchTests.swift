import Foundation
import XCTest
@testable import MaxKit

/// Watching a run live (task 579): which picture the run offers, when the
/// mini player floats instead of the card, where a drag may park it, and
/// the inspector's status line. All pure, so the rules are tests, not hopes.
final class LiveWatchTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)

    // MARK: - Which picture

    func testNoPictureBeforeTheRunUsesBrowserOrMac() {
        let transcript = startingRun(with: "Hi", at: now, in: .idle(messages: []))
        XCTAssertNil(liveWatchKind(for: transcript))
        XCTAssertFalse(showsLiveBrowserCard(transcript))
        XCTAssertFalse(showsLiveDesktopCard(transcript))
    }

    func testBrowserUseOffersTheBrowser() {
        let transcript = run(tools: ["browser_navigate"])
        XCTAssertEqual(liveWatchKind(for: transcript), .browser)
        XCTAssertTrue(showsLiveBrowserCard(transcript))
        XCTAssertFalse(showsLiveDesktopCard(transcript))
    }

    func testDesktopUseOffersTheDesktop() {
        let transcript = run(tools: ["desktop_look"])
        XCTAssertEqual(liveWatchKind(for: transcript), .desktop)
        XCTAssertTrue(showsLiveDesktopCard(transcript))
        XCTAssertFalse(showsLiveBrowserCard(transcript))
        XCTAssertEqual(
            liveDesktopStepText(for: transcript, locale: Locale(identifier: "en_US")),
            "Using your Mac"
        )
    }

    func testTheMostRecentPictureWinsAndStays() {
        var transcript = run(tools: ["browser_navigate", "desktop_act"])
        XCTAssertEqual(liveWatchKind(for: transcript), .desktop)
        // Another tool, then reply text: the picture does not flicker back.
        transcript = applying(
            .toolCall(id: "c9", name: "memory_write", argumentsJSON: nil),
            at: now, to: transcript)
        transcript = applying(.textDelta("Done soon"), at: now, to: transcript)
        XCTAssertEqual(liveWatchKind(for: transcript), .desktop)
    }

    func testThePictureGoesWhenTheRunEnds() {
        let done = applying(.done, at: now, to: run(tools: ["desktop_look"]))
        XCTAssertNil(liveWatchKind(for: done))
        XCTAssertFalse(done.desktopUsedInRun)
        XCTAssertNil(done.lastLiveKind)
    }

    func testAPrefixedDesktopToolStillCounts() {
        let transcript = run(tools: ["mcp__max__desktop_act"])
        XCTAssertTrue(transcript.desktopUsedInRun)
        XCTAssertEqual(liveWatchKind(for: transcript), .desktop)
    }

    // MARK: - The mini player shows

    func testMiniPlayerFloatsOnlyWhileTheCardIsAway() {
        XCTAssertTrue(showsLiveMiniPlayer(kind: .browser, cardVisible: false, viewerOpen: false))
        XCTAssertFalse(showsLiveMiniPlayer(kind: .browser, cardVisible: true, viewerOpen: false))
        XCTAssertFalse(showsLiveMiniPlayer(kind: .desktop, cardVisible: false, viewerOpen: true))
        XCTAssertFalse(showsLiveMiniPlayer(kind: nil, cardVisible: false, viewerOpen: false))
    }

    // MARK: - Dragging stays in bounds

    func testClampKeepsThePlayerInsideTheBounds() {
        let bounds = CGRect(x: 0, y: 100, width: 390, height: 600)
        let size = CGSize(width: LiveMiniPlayerMetrics.width, height: 145)
        XCTAssertEqual(
            clampedLiveMiniOrigin(CGPoint(x: -50, y: 0), size: size, in: bounds),
            CGPoint(x: 8, y: 108)
        )
        XCTAssertEqual(
            clampedLiveMiniOrigin(CGPoint(x: 999, y: 999), size: size, in: bounds),
            CGPoint(x: 390 - 8 - 184, y: 700 - 8 - 145)
        )
        XCTAssertEqual(
            clampedLiveMiniOrigin(CGPoint(x: 40, y: 300), size: size, in: bounds),
            CGPoint(x: 40, y: 300)
        )
    }

    func testDefaultRestIsBottomTrailingAboveTheComposer() {
        let bounds = CGRect(x: 0, y: 100, width: 390, height: 600)
        let size = CGSize(width: 184, height: 145)
        XCTAssertEqual(
            defaultLiveMiniOrigin(size: size, in: bounds),
            CGPoint(x: 390 - 8 - 184, y: 700 - 8 - 145)
        )
    }

    func testMiniPlayerMeasuresMatchTheDesign() {
        XCTAssertEqual(LiveMiniPlayerMetrics.width, 184)
        XCTAssertEqual(LiveMiniPlayerMetrics.cornerRadius, 16)
        XCTAssertEqual(LiveMiniPlayerMetrics.pillHeight, 44)
    }

    // MARK: - The inspector status line

    func testStatusLineNamesLiveHDAndSite() {
        XCTAssertEqual(
            liveStatusLine(
                live: "Live", frameWidth: 1280, site: "example.com", youHaveControl: nil),
            "Live · HD · example.com"
        )
    }

    func testStatusLineDropsMissingParts() {
        XCTAssertEqual(
            liveStatusLine(live: "Live", frameWidth: 800, site: nil, youHaveControl: nil),
            "Live"
        )
        XCTAssertEqual(
            liveStatusLine(live: "Live", frameWidth: nil, site: "example.com", youHaveControl: nil),
            "Live · example.com"
        )
    }

    func testStatusLineIsTheOwnersControlAlone() {
        XCTAssertEqual(
            liveStatusLine(
                live: "Live", frameWidth: 1280, site: "example.com",
                youHaveControl: "You have control"),
            "You have control"
        )
    }

    // MARK: - Helpers

    /// A running transcript whose run called the named tools in order.
    private func run(tools: [String]) -> ChatTranscript {
        var transcript = startingRun(with: "Work", at: now, in: .idle(messages: []))
        for (index, tool) in tools.enumerated() {
            transcript = applying(
                .toolCall(
                    id: "c\(index)", name: tool,
                    argumentsJSON: tool.contains("navigate")
                        ? #"{"url": "https://example.com/"}"# : nil),
                at: now, to: transcript)
        }
        return transcript
    }
}
