import Foundation
import XCTest
@testable import MaxKit

/// After a short engine restart the new chat session takes over the open
/// browser sheet's stream from the one it replaces, but only on the same
/// maxd and token. Nothing here touches the network: making a live model
/// opens no socket until a view starts it.
@MainActor
final class ChatLiveBrowserAdoptionTests: XCTestCase {

    func testTheNewSessionTakesOverTheModelOnTheSameEndpoint() async throws {
        let previous = makeSession(token: "token")
        let made = await previous.makeLiveBrowserModel()
        let model = try XCTUnwrap(made)
        let next = makeSession(token: "token")
        XCTAssertTrue(next.adoptLiveBrowserModel(from: previous) === model)
        XCTAssertTrue(next.liveBrowserModel === model)
    }

    func testAnotherTokenNeverTakesOverTheModel() async throws {
        let previous = makeSession(token: "old-token")
        let made = await previous.makeLiveBrowserModel()
        _ = try XCTUnwrap(made)
        let next = makeSession(token: "new-token")
        XCTAssertNil(next.adoptLiveBrowserModel(from: previous))
        XCTAssertNil(next.liveBrowserModel)
    }

    func testAnotherEngineNeverTakesOverTheModel() async throws {
        let previous = makeSession(token: "token", url: "http://maxd.test")
        let made = await previous.makeLiveBrowserModel()
        _ = try XCTUnwrap(made)
        let next = makeSession(token: "token", url: "http://other.test")
        XCTAssertNil(next.adoptLiveBrowserModel(from: previous))
    }

    func testNothingIsTakenOverWhenNoBrowserWasOpen() {
        let previous = makeSession(token: "token")
        let next = makeSession(token: "token")
        XCTAssertNil(next.adoptLiveBrowserModel(from: previous))
        XCTAssertNil(next.liveBrowserModel)
    }

    func testASessionWithItsOwnModelKeepsIt() async throws {
        let previous = makeSession(token: "token")
        let inherited = await previous.makeLiveBrowserModel()
        _ = try XCTUnwrap(inherited)
        let next = makeSession(token: "token")
        let made = await next.makeLiveBrowserModel()
        let own = try XCTUnwrap(made)
        XCTAssertNil(next.adoptLiveBrowserModel(from: previous))
        XCTAssertTrue(next.liveBrowserModel === own)
    }

    private func makeSession(token: String, url: String = "http://maxd.test") -> ChatSession {
        let client = MaxClient(
            baseURL: URL(string: url)!,
            deviceToken: token,
            session: URLSession(configuration: .ephemeral),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 10)
        )
        return ChatSession(client: client, speaker: QuietSpeaker(), cacheStore: nil, lastReached: nil)
    }
}

/// Speaks nothing: these sessions never send.
@MainActor
private final class QuietSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
