import Foundation
import XCTest
@testable import MaxKit

/// The live view against a real maxd. Skipped unless both
/// `MAX_INTEGRATION_URL` and `MAX_INTEGRATION_TOKEN` are set, so CI without
/// a running engine stays green.
final class LiveClientIntegrationTests: XCTestCase {

    private func makeClient() throws -> (LiveClient, URL, String) {
        guard let urlString = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let httpURL = URL(string: urlString),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        guard let wsURL = liveWebSocketBaseURL(from: httpURL) else {
            throw XCTSkip("MAX_INTEGRATION_URL is not a valid URL")
        }
        return (LiveClient(session: .shared), wsURL, token)
    }

    /// A wrong token closes the connection with 4401, which surfaces as
    /// `LiveClientError.unauthorized`.
    func testWrongTokenIsUnauthorized() async throws {
        let (client, baseURL, _) = try makeClient()
        var seenError: (any Error)?
        do {
            for try await _ in client.connect(
                baseURL: baseURL, token: "wrong-token", stream: .browser,
                maxWidth: 1280, maxHeight: 800
            ) {
                XCTFail("no frames expected with a wrong token")
            }
        } catch {
            seenError = error
        }
        XCTAssertEqual(seenError as? LiveClientError, .unauthorized)
    }

    /// With a valid token, watching the browser yields at least one frame
    /// once a browser tool opened a page. Skipped when no page is open:
    /// the 4401 path above is the assertion that runs without a browser.
    func testBrowserFrameAgainstRealMaxd() async throws {
        let (client, baseURL, token) = try makeClient()
        let stream = client.connect(
            baseURL: baseURL, token: token, stream: .browser, maxWidth: 1280, maxHeight: 800
        )
        let frame = try await firstFrame(from: stream, within: 10)
        try await client.stop()
        guard let frame else {
            throw XCTSkip("no browser page is open; no live frame arrived")
        }
        XCTAssertEqual(frame.stream, .browser)
        XCTAssertEqual(frame.frameType, .jpeg)
    }

    /// Races the stream against a deadline: the first frame, or nil when
    /// the deadline passes first. Idle reports are not frames: the wait
    /// goes on past them.
    private func firstFrame(
        from stream: AsyncThrowingStream<LiveStreamEvent, Error>,
        within seconds: UInt64
    ) async throws -> LiveFrame? {
        try await withThrowingTaskGroup(of: LiveFrame?.self) { group in
            group.addTask {
                for try await event in stream {
                    if case .frame(let frame) = event {
                        return frame
                    }
                }
                return nil
            }
            group.addTask {
                try await Task.sleep(nanoseconds: seconds * 1_000_000_000)
                return nil
            }
            let first = try await group.next() ?? nil
            group.cancelAll()
            return first
        }
    }
}
