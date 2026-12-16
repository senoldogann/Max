import Foundation
import XCTest
@testable import MaxKit

/// The live browser card and the status line are pure functions of the
/// transcript: when the card shows, what step it names, and what the chrome
/// says while Max works.
final class ChatLiveBrowserTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)
    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")

    // MARK: - The host in a navigate call

    func testHostComesFromTheNavigateURL() {
        XCTAssertEqual(
            browserHost(fromArgumentsJSON: #"{"url": "https://www.youtube.com/watch?v=x"}"#),
            "www.youtube.com"
        )
    }

    func testHostDropsThePathQueryAndPort() {
        XCTAssertEqual(
            browserHost(fromArgumentsJSON: #"{"url": "https://example.com:8443/a?b=c"}"#),
            "example.com"
        )
    }

    func testHostIsNilWithoutAURL() {
        XCTAssertNil(browserHost(fromArgumentsJSON: nil))
        XCTAssertNil(browserHost(fromArgumentsJSON: #"{"steps": []}"#))
        XCTAssertNil(browserHost(fromArgumentsJSON: "not json"))
        XCTAssertNil(browserHost(fromArgumentsJSON: #"{"url": "about:blank"}"#))
        XCTAssertNil(browserHost(fromArgumentsJSON: #"{"url": ""}"#))
    }

    // MARK: - The card shows

    func testCardShowsWhileTheRunBrowses() {
        let transcript = browsingRun()
        XCTAssertTrue(showsLiveBrowserCard(transcript))
    }

    func testCardHidesWithoutBrowserUse() {
        var transcript = startingRun(with: "Hi", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(id: "c1", name: "memory_write", argumentsJSON: nil), at: now, to: transcript)
        XCTAssertFalse(showsLiveBrowserCard(transcript))
    }

    func testCardHidesWhenTheReplyPopsIn() {
        let done = applying(.done, at: now, to: browsingRun())
        XCTAssertFalse(showsLiveBrowserCard(done))
    }

    func testCardHidesWhenTheRunFails() {
        let failed = applying(
            .error(code: .quota, message: "limit used up", detail: nil), at: now, to: browsingRun())
        XCTAssertFalse(showsLiveBrowserCard(failed))
    }

    func testCardStaysWhileTheRunWaitsOnTheOwner() {
        var transcript = browsingRun()
        transcript = applying(
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .send, categories: [.send], summary: "Send the reply")),
            at: now, to: transcript)
        XCTAssertTrue(transcript.hasPendingApproval)
        XCTAssertTrue(showsLiveBrowserCard(transcript))
    }

    func testCardStaysWhileTheReplyStreamsAfterBrowsing() {
        var transcript = browsingRun()
        transcript = applying(.textDelta("Here is what I found."), at: now, to: transcript)
        XCTAssertNil(transcript.activeToolName)
        XCTAssertTrue(showsLiveBrowserCard(transcript))
    }

    func testCardKeepsTheLastHostAfterAnotherTool() {
        var transcript = browsingRun()
        transcript = applying(
            .toolCall(id: "c2", name: "memory_write", argumentsJSON: nil), at: now, to: transcript)
        XCTAssertEqual(transcript.browserHost, "example.com")
        XCTAssertTrue(showsLiveBrowserCard(transcript))
    }

    func testHostFollowsTheLatestNavigation() {
        var transcript = browsingRun()
        transcript = applying(
            .toolCall(
                id: "c2", name: "browser_navigate",
                argumentsJSON: #"{"url": "https://news.example.org/"}"#),
            at: now, to: transcript)
        XCTAssertEqual(transcript.browserHost, "news.example.org")
    }

    func testAToolWithTheProviderPrefixStillCounts() {
        var transcript = startingRun(with: "Open example.com", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(
                id: "c1", name: "mcp__max__browser_navigate",
                argumentsJSON: #"{"url": "https://example.com/"}"#),
            at: now, to: transcript)
        XCTAssertTrue(transcript.browserUsedInRun)
        XCTAssertEqual(transcript.browserHost, "example.com")
    }

    // MARK: - The card's step words

    func testStepTextIsKindPlusHost() {
        let transcript = browsingRun()
        XCTAssertEqual(liveBrowserStepText(for: transcript, locale: english), "Browsing example.com")
        XCTAssertEqual(liveBrowserStepText(for: transcript, locale: turkish), "example.com sitesinde geziniyor")
    }

    func testStepTextWithoutANavigationHasNoHost() {
        var transcript = startingRun(with: "Look at this page", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(id: "c1", name: "browser_look", argumentsJSON: nil), at: now, to: transcript)
        XCTAssertEqual(liveBrowserStepText(for: transcript, locale: english), "Browsing the web")
        XCTAssertEqual(liveBrowserStepText(for: transcript, locale: turkish), "Web’de geziniyor")
    }

    func testStepTextIsNilWithoutBrowserUse() {
        XCTAssertNil(liveBrowserStepText(for: .idle(messages: []), locale: english))
    }

    // MARK: - The status line

    func testStatusLineFollowsTheCurrentTool() {
        let transcript = browsingRun()
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: english),
            ChatStatusLine(
                text: "Browsing example.com", needsApproval: false,
                scrollsToPendingCard: false, isRunActive: true
            )
        )
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: turkish),
            ChatStatusLine(
                text: "example.com sitesinde geziniyor", needsApproval: false,
                scrollsToPendingCard: false, isRunActive: true
            )
        )
    }

    func testStatusLineNamesOtherKinds() {
        let expected: [(String, String, String)] = [
            ("desktop_act", "Using your Mac", "Mac’ini kullanıyor"),
            ("goal_list", "Looking at your goals", "Hedeflerine bakıyor"),
            ("goal_update_progress", "Updating your goals", "Hedeflerini güncelliyor"),
            ("memory_write", "Updating its memory", "Hafızasını güncelliyor"),
            ("subagent", "Starting a helper", "Bir yardımcı başlatıyor"),
        ]
        for (tool, englishText, turkishText) in expected {
            var transcript = startingRun(with: "Go", at: now, in: .idle(messages: []))
            transcript = applying(
                .toolCall(id: "c1", name: tool, argumentsJSON: nil), at: now, to: transcript)
            XCTAssertEqual(
                chatStatusLine(
                    for: transcript, pendingCardVisible: false, locale: english
                )?.text, englishText, tool)
            XCTAssertEqual(
                chatStatusLine(
                    for: transcript, pendingCardVisible: false, locale: turkish
                )?.text, turkishText, tool)
        }
    }

    func testStatusLineNeedsApprovalWhileWaiting() {
        var transcript = browsingRun()
        transcript = applying(
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .send, categories: [.send], summary: "Send the reply")),
            at: now, to: transcript)
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: english),
            ChatStatusLine(
                text: "Approval needed", needsApproval: true,
                scrollsToPendingCard: true
            )
        )
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: turkish),
            ChatStatusLine(
                text: "Onay gerekiyor", needsApproval: true,
                scrollsToPendingCard: true
            )
        )
    }

    /// Decision 3317 (one place per thing): a status line naming a
    /// waiting approval scrolls to the card when it waits in the open
    /// chat, and opens the approvals list only for another chat's card.
    func testApprovalStatusTapScrollsToTheOpenChatsCard() {
        XCTAssertEqual(
            approvalStatusTap(hasPendingInOpenChat: true, pendingApprovalsElsewhere: 0), .scrollToCard)
        XCTAssertEqual(
            approvalStatusTap(hasPendingInOpenChat: true, pendingApprovalsElsewhere: 2), .scrollToCard)
        XCTAssertEqual(
            approvalStatusTap(hasPendingInOpenChat: false, pendingApprovalsElsewhere: 2), .openApprovals)
        XCTAssertEqual(
            approvalStatusTap(hasPendingInOpenChat: false, pendingApprovalsElsewhere: 0), .none)
    }

    /// The scroll aims at the oldest card still waiting in this chat;
    /// decided cards and other chats never count.
    func testPendingCardNamesTheOldestWaitingCard() {
        var transcript = browsingRun()
        XCTAssertNil(transcript.pendingCard)
        transcript = applying(
            .approvalRequested(ApprovalRequestedEvent(id: "a1", category: .send, categories: [.send], summary: "Send the reply")),
            at: now, to: transcript)
        transcript = applying(
            .approvalRequested(ApprovalRequestedEvent(id: "a2", category: .send, categories: [.send], summary: "Send another")),
            at: now, to: transcript)
        XCTAssertEqual(transcript.pendingCard, .approval("a1"))
    }

    /// One place per thing (decision 3317): while the pending card is on
    /// screen the caption reads the normal status, and the waiting
    /// caption, which scrolls to the card, shows only out of sight.
    func testWaitingCaptionShowsOnlyWhileTheCardIsOutOfSight() {
        var transcript = browsingRun()
        transcript = applying(
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .send, categories: [.send], summary: "Send the reply")),
            at: now, to: transcript)
        XCTAssertEqual(transcript.pendingCard, .approval("a1"))
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: true, locale: english),
            ChatStatusLine(
                text: "Browsing example.com", needsApproval: false,
                scrollsToPendingCard: false
            )
        )
        let waiting = chatStatusLine(for: transcript, pendingCardVisible: false, locale: english)
        XCTAssertEqual(waiting?.text, "Approval needed")
        XCTAssertEqual(waiting?.scrollsToPendingCard, true)

        // A secret request follows the same rule, and wins the caption
        // over an approval.
        transcript = applying(
            .secretRequested(
                SecretRequestedEvent(
                    id: "s1", label: "Example password", reason: "To sign in",
                    site: "example.com", kind: .password
                )
            ),
            at: now, to: transcript)
        XCTAssertEqual(transcript.pendingCard, .secret("s1"))
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: true, locale: turkish)?.text,
            "example.com sitesinde geziniyor"
        )
        let secretWaiting = chatStatusLine(
            for: transcript, pendingCardVisible: false, locale: turkish)
        XCTAssertEqual(secretWaiting?.text, "Bilgi gerekiyor")
        XCTAssertEqual(secretWaiting?.scrollsToPendingCard, true)
    }

    /// Task 918 (dot's review of #1066): the shimmer stops while any
    /// card waits on the owner, visible or off-screen, and resumes
    /// after the answer; the visible-card wording stays.
    func testShimmerStopsWhileAnyCardWaitsOnTheOwner() {
        let events: [(String, RunEvent, String)] = [
            (
                "approval",
                .approvalRequested(
                    ApprovalRequestedEvent(
                        id: "a1", category: .send, categories: [.send],
                        summary: "Send the reply")),
                "Approval needed"
            ),
            (
                "secret",
                .secretRequested(
                    SecretRequestedEvent(
                        id: "s1", label: "Example password", reason: "To sign in",
                        site: "example.com", kind: .password)),
                "Information needed"
            ),
            (
                "help", .helpRequested(HelpRequestedEvent(id: "h1", kind: .login)),
                "Information needed"
            ),
        ]
        for (kind, event, waitingText) in events {
            let transcript = applying(event, at: now, to: browsingRun())
            let visible = chatStatusLine(
                for: transcript, pendingCardVisible: true, locale: english)
            XCTAssertEqual(visible?.text, "Browsing example.com", kind)
            XCTAssertEqual(visible?.isRunActive, false, kind)
            let offScreen = chatStatusLine(
                for: transcript, pendingCardVisible: false, locale: english)
            XCTAssertEqual(offScreen?.text, waitingText, kind)
            XCTAssertEqual(offScreen?.isRunActive, false, kind)
        }
        var transcript = applying(events[0].1, at: now, to: browsingRun())
        transcript = applying(
            .approvalResolved(id: "a1", status: .allowed), at: now, to: transcript)
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: true, locale: english)?
                .isRunActive,
            true)
    }

    /// A run cut off by a lost connection stops running but keeps its last
    /// tool; the line must not keep saying Max is browsing while offline.
    func testStatusLineIsEmptyOnceTheRunStops() {
        var transcript = browsingRun()
        transcript.isRunning = false
        XCTAssertNil(chatStatusLine(for: transcript, pendingCardVisible: false, locale: english))
    }

    /// The stream dropping with the engine clears everything that says Max
    /// is at work, and keeps the owner's run for the reload on reconnect.
    func testALostStreamLeavesNoStatusLineOrBrowserCard() {
        let running = browsingRun()
        let lost = losingRunStream(running)
        XCTAssertNil(chatStatusLine(for: lost, pendingCardVisible: false, locale: english))
        XCTAssertFalse(showsLiveBrowserCard(lost))
        XCTAssertNil(lost.browserHost)
        XCTAssertEqual(lost.messages.map(\.runState), running.messages.map(\.runState))
    }

    func testStatusLineIsEmptyForAnUnknownTool() {
        var transcript = startingRun(with: "Go", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(id: "c1", name: "teleport", argumentsJSON: nil), at: now, to: transcript)
        XCTAssertNil(chatStatusLine(for: transcript, pendingCardVisible: false, locale: english))
    }

    func testStatusLineIsEmptyWhileTheReplyStreams() {
        var transcript = browsingRun()
        transcript = applying(.textDelta("Here is what I found."), at: now, to: transcript)
        XCTAssertNil(chatStatusLine(for: transcript, pendingCardVisible: false, locale: english))
    }

    func testAWebSearchSaysItSearchesWithoutTheBrowserCard() {
        var transcript = startingRun(with: "Weather in Ankara?", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(id: "c1", name: "web_search", argumentsJSON: #"{"query": "Ankara weather"}"#),
            at: now, to: transcript)
        XCTAssertFalse(showsLiveBrowserCard(transcript))
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: english),
            ChatStatusLine(
                text: "Searching the web", needsApproval: false,
                scrollsToPendingCard: false, isRunActive: true
            )
        )
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: turkish),
            ChatStatusLine(
                text: "Web’de arıyor", needsApproval: false,
                scrollsToPendingCard: false, isRunActive: true
            )
        )
    }

    func testAWebSearchAfterBrowsingDoesNotNameTheLastPage() {
        var transcript = browsingRun()
        transcript = applying(
            .toolCall(id: "c2", name: "web_search", argumentsJSON: nil), at: now, to: transcript)
        XCTAssertEqual(
            chatStatusLine(for: transcript, pendingCardVisible: false, locale: english)?.text,
            "Searching the web")
        XCTAssertTrue(showsLiveBrowserCard(transcript))
    }

    func testStatusLineIsEmptyWhenIdle() {
        XCTAssertNil(
            chatStatusLine(for: .idle(messages: []), pendingCardVisible: false, locale: english))
    }

    // MARK: - The tool to kind map

    func testEveryMappedToolHasAKind() {
        let expected: [String: ActivityActionKind] = [
            "web_search": .browsedWeb,
            "browser_navigate": .browsedWeb,
            "browser_look": .browsedWeb,
            "browser_find": .browsedWeb,
            "browser_act": .browsedWeb,
            "browser_check": .browsedWeb,
            "desktop_look": .usedMac,
            "desktop_search": .usedMac,
            "desktop_act": .usedMac,
            "goal_list": .readGoals,
            "goal_update_progress": .updatedGoals,
            "memory_recall": .readMemory,
            "memory_write": .updatedMemory,
            "memory_append": .updatedMemory,
        ]
        for (tool, kind) in expected {
            XCTAssertEqual(actionKind(forTool: tool), kind, tool)
            XCTAssertEqual(actionKind(forTool: "mcp__max__\(tool)"), kind, tool)
        }
    }

    func testAnUnmappedToolHasNoKind() {
        XCTAssertNil(actionKind(forTool: "teleport"))
    }

    // MARK: - Helpers

    /// A run that navigated to example.com and is still going.
    private func browsingRun() -> ChatTranscript {
        var transcript = startingRun(with: "Open example.com", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(
                id: "c1", name: "browser_navigate",
                argumentsJSON: #"{"url": "https://example.com/"}"#),
            at: now, to: transcript)
        return transcript
    }
}
