import XCTest
@testable import MaxKit

/// `max://ask?q=…` and `max://show/<screen>`: what each link means and what
/// it refuses.
final class MaxDeepLinkTests: XCTestCase {

    // MARK: - Round trips

    func testAskLinkRoundTripsEveryAwkwardQuestion() throws {
        let questions = [
            "What is 2 + 2?",
            "a&b=c#d",
            "Türkçe: ğüşiöç İI",
            "100% + 50% off",
            "line one\nline two",
            "quote \"and\" 'apostrophe'",
            "🚀 launch the report",
            "path/like?this=that",
        ]
        for text in questions {
            let question = try XCTUnwrap(MaxQuestion(text), text)
            let link = MaxDeepLink.ask(question)
            XCTAssertEqual(MaxDeepLink(url: link.url), link, text)
        }
    }

    func testAskLinkCarriesTextAsAscii() throws {
        let question = try XCTUnwrap(MaxQuestion("Yarın hava nasıl?"))
        let url = MaxDeepLink.ask(question).url
        XCTAssertTrue(
            url.absoluteString.allSatisfy(\.isASCII),
            "The link must survive a paste anywhere: \(url.absoluteString)"
        )
    }

    func testAskLinkEscapesTheQueryReservedCharacters() throws {
        let question = try XCTUnwrap(MaxQuestion("a&b=c#d+e"))
        let components = try XCTUnwrap(
            URLComponents(url: MaxDeepLink.ask(question).url, resolvingAgainstBaseURL: false)
        )
        XCTAssertEqual(components.percentEncodedQuery, "q=a%26b%3Dc%23d%2Be")
    }

    func testShowLinkRoundTripsEveryScreen() {
        for screen in MaxScreen.allCases {
            let link = MaxDeepLink.show(screen)
            XCTAssertEqual(MaxDeepLink(url: link.url), link, screen.rawValue)
        }
    }

    /// The widget's needs-you tap (task 456): Approvals is a screen
    /// a link can name, and it needs no chat session to open.
    func testApprovalsLinkRoundTrips() {
        XCTAssertEqual(decode("max://show/approvals"), .show(.approvals))
        XCTAssertEqual(
            MaxDeepLink.show(.approvals).url.absoluteString,
            "max://show/approvals")
        XCTAssertFalse(MaxDeepLink.show(.approvals).needsChatSession)
    }

    // MARK: - Compose links (task 456)

    func testComposeLinkRoundTrips() {
        XCTAssertEqual(decode("max://compose"), .compose)
        XCTAssertEqual(decode("max://compose/"), .compose)
        XCTAssertEqual(MaxDeepLink.compose.url.absoluteString, "max://compose")
        XCTAssertEqual(MaxDeepLink(url: MaxDeepLink.compose.url), .compose)
    }

    /// A compose focuses the session's composer, so on a cold start
    /// it waits for the session like an ask does.
    func testComposeNeedsTheChatSession() {
        XCTAssertTrue(MaxDeepLink.compose.needsChatSession)
    }

    func testRefusesAComposeThatCarriesAnything() {
        XCTAssertNil(decode("max://compose/hello"))
        XCTAssertNil(decode("max://compose?q=hi"))
        XCTAssertNil(decode("max://compose?other=hi"))
    }

    func testShowLinkUsesTheScreensRawValue() {
        XCTAssertEqual(MaxDeepLink.show(.schedules).url.absoluteString, "max://show/schedules")
    }

    func testAskLinkUsesTheAskHostAndTheQuestionItem() throws {
        let question = try XCTUnwrap(MaxQuestion("hello"))
        XCTAssertEqual(MaxDeepLink.ask(question).url.absoluteString, "max://ask?q=hello")
    }

    // MARK: - What is not a link

    func testRefusesAnotherScheme() {
        XCTAssertNil(decode("https://ask?q=hi"))
        XCTAssertNil(decode("maxkit://ask?q=hi"))
    }

    func testRefusesAnUnknownHost() {
        XCTAssertNil(decode("max://open/chat"))
        XCTAssertNil(decode("max:///chat"))
    }

    func testRefusesAnAskWithoutAQuestion() {
        XCTAssertNil(decode("max://ask"))
        XCTAssertNil(decode("max://ask?q="))
        XCTAssertNil(decode("max://ask?q=%20%20"))
        XCTAssertNil(decode("max://ask?other=hi"))
    }

    func testRefusesAnAskWithAPath() {
        XCTAssertNil(decode("max://ask/hi?q=hi"))
    }

    func testRefusesAQuestionPastTheCap() throws {
        let long = String(repeating: "a", count: MaxQuestion.maxLength + 1)
        var components = URLComponents()
        components.scheme = "max"
        components.host = "ask"
        components.queryItems = [URLQueryItem(name: "q", value: long)]
        let url = try XCTUnwrap(components.url)

        XCTAssertNil(MaxDeepLink(url: url))
    }

    func testRefusesAShowWithoutAKnownScreen() {
        XCTAssertNil(decode("max://show"))
        XCTAssertNil(decode("max://show/"))
        XCTAssertNil(decode("max://show/settings"))
        XCTAssertNil(decode("max://show/chat/extra"))
    }

    // MARK: - Conversation links (task 617)

    func testConversationLinkRoundTripsWithAndWithoutARun() {
        for link in [
            MaxDeepLink.conversation("chat-1", runID: "run-2"),
            MaxDeepLink.conversation("chat-1", runID: nil),
        ] {
            XCTAssertEqual(MaxDeepLink(url: link.url), link)
        }
        XCTAssertEqual(
            MaxDeepLink.conversation("chat-1", runID: "run-2").url.absoluteString,
            "max://conversation/chat-1?run=run-2")
    }

    func testRefusesAConversationLinkThatNamesNothingClear() {
        XCTAssertNil(decode("max://conversation"))
        XCTAssertNil(decode("max://conversation/"))
        XCTAssertNil(decode("max://conversation/chat-1/extra"))
        XCTAssertNil(decode("max://conversation/chat-1?run="))
        XCTAssertNil(decode("max://conversation/chat-1?run=a&run=b"))
        XCTAssertNil(decode("max://conversation/chat-1?other=a"))
    }

    // MARK: - Spelling rules

    func testSchemeAndHostAreCaseInsensitive() {
        XCTAssertEqual(decode("MAX://SHOW/Goals"), .show(.goals))
    }

    func testTrailingSlashIsAllowedOnShow() {
        XCTAssertEqual(decode("max://show/goals/"), .show(.goals))
    }

    func testQuestionIsTrimmedOnTheWayIn() throws {
        let hello = try XCTUnwrap(MaxQuestion("hello"))
        XCTAssertEqual(decode("max://ask?q=%20hello%20"), .ask(hello))
    }

    func testPlusInAQuestionStaysAPlus() throws {
        // The builder never writes `+` for a space, so a `+` in a query is
        // the character itself, as URLComponents reads it.
        let question = try XCTUnwrap(MaxQuestion("a+b"))
        XCTAssertEqual(decode("max://ask?q=a+b"), .ask(question))
    }

    // MARK: - Helper

    /// The link a pasted URL string names, for the tests that pin what one
    /// should do.
    private func decode(_ text: String) -> MaxDeepLink? {
        guard let url = URL(string: text) else {
            XCTFail("Not a URL: \(text)")
            return nil
        }
        return MaxDeepLink(url: url)
    }
}
