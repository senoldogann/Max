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

    /// Found in review of PR #479: `desktop_search`, which main added beside
    /// `desktop_look` and `desktop_act`, was not a desktop tool here, so a
    /// run searching the Mac showed no desktop card and no watch button.
    func testEveryDesktopToolOffersTheDesktop() {
        XCTAssertEqual(desktopToolNames, ["desktop_look", "desktop_search", "desktop_act"])
        for tool in desktopToolNames {
            let transcript = run(tools: [tool])
            XCTAssertEqual(liveWatchKind(for: transcript), .desktop, tool)
            XCTAssertTrue(showsLiveDesktopCard(transcript), tool)
            XCTAssertEqual(actionKind(forTool: tool), .usedMac, tool)
        }
        for tool in browserToolNames {
            XCTAssertEqual(actionKind(forTool: tool), .browsedWeb, tool)
        }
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
                state: .live, live: "Live", stateText: "Live",
                frameWidth: 1280, site: "example.com", youHaveControl: nil),
            "Live · HD · example.com"
        )
    }

    func testStatusLineDropsMissingParts() {
        XCTAssertEqual(
            liveStatusLine(
                state: .live, live: "Live", stateText: "Live",
                frameWidth: 800, site: nil, youHaveControl: nil),
            "Live"
        )
        XCTAssertEqual(
            liveStatusLine(
                state: .live, live: "Live", stateText: "Live",
                frameWidth: nil, site: "example.com", youHaveControl: nil),
            "Live · example.com"
        )
    }

    func testStatusLineIsTheOwnersControlAlone() {
        XCTAssertEqual(
            liveStatusLine(
                state: .live, live: "Live", stateText: "Live",
                frameWidth: 1280, site: "example.com", youHaveControl: "You have control"),
            "You have control"
        )
    }

    /// Found in review of PR #479: the inspector's status line said
    /// "Live · HD · example.com" while the stream was down, because it was
    /// built from the last frame alone. A picture that is not live shows
    /// its state's words and nothing of the stale frame.
    func testStatusLineNeverSaysLiveWhileTheStreamIsDown() {
        for state: LivePictureState in [.connecting, .reconnecting, .idle, .ended, .failed] {
            XCTAssertEqual(
                liveStatusLine(
                    state: state, live: "Live", stateText: "down",
                    frameWidth: 1280, site: "example.com", youHaveControl: nil),
                "down",
                "\(state) read as live"
            )
        }
    }

    /// Found by the merge queue's Mac pre-check of PR #267: this branch
    /// added `.reconnecting` to the display state, and the picture-state
    /// switch main added meanwhile did not handle it, so MaxKit did not
    /// compile. A reconnecting picture is its own state, never live and
    /// never plain connecting: the owner already had a picture.
    func testBrowserPictureStateFollowsTheStream() {
        XCTAssertEqual(browserPictureState(display: .live, failed: false), .live)
        XCTAssertEqual(browserPictureState(display: .waiting, failed: false), .connecting)
        XCTAssertEqual(browserPictureState(display: .reconnecting, failed: false), .reconnecting)
        XCTAssertEqual(browserPictureState(display: .idle, failed: false), .idle)
        XCTAssertEqual(browserPictureState(display: .ended(error: nil), failed: false), .ended)
        XCTAssertEqual(browserPictureState(display: .live, failed: true), .failed)
    }

    func testBrowserStreamEndingTurnsTheStateFromLive() {
        var stream = LiveBrowserStreamState()
        stream.apply(.browserIdle(false))
        stream.hasFrame = true
        XCTAssertEqual(browserPictureState(display: stream.display, failed: false), .live)
        stream.applyStreamEnded()
        XCTAssertEqual(browserPictureState(display: stream.display, failed: false), .ended)
    }

    func testDesktopPictureStateFollowsTheStream() {
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: false, isStreaming: true, hasFrame: true,
                viewerCount: 1),
            .live)
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: false, isStreaming: true, hasFrame: false,
                viewerCount: 1),
            .connecting)
        // The socket dropped and the client is retrying: the last frame
        // stays on screen but must not read as live.
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: true, isStreaming: true, hasFrame: true,
                viewerCount: 1),
            .reconnecting)
        // A clean close after reconnecting: the model leaves its
        // reconnecting flag set, but the stream is dead, so the state
        // is ended, never reconnecting forever.
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: true, isStreaming: false, hasFrame: true,
                viewerCount: 1),
            .ended)
        // The stream closed while a view still owns it: down, even with a
        // frame date left over.
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: false, isStreaming: false, hasFrame: true,
                viewerCount: 1),
            .ended)
        XCTAssertEqual(
            desktopPictureState(
                failed: false, isReconnecting: false, isStreaming: false, hasFrame: false,
                viewerCount: 0),
            .connecting)
        XCTAssertEqual(
            desktopPictureState(
                failed: true, isReconnecting: true, isStreaming: true, hasFrame: true,
                viewerCount: 1),
            .failed)
    }

    // MARK: - One expand path

    /// Found in review of PR #479: the Mac inspector's picture opened a
    /// sheet on one click while a double click opened the viewer window.
    /// Where the caller owns the expand path, the picture's own gesture is
    /// the double click that calls it (`docs/mac-design.md`).
    func testCallerExpandPathIsTheDoubleClick() {
        XCTAssertEqual(liveExpandTapCount(callerExpands: true), 2)
        XCTAssertEqual(liveExpandTapCount(callerExpands: false), 1)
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
