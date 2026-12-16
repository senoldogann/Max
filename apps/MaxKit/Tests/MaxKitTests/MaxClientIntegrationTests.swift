import Foundation
import XCTest
@testable import MaxKit

/// A full conversation against a real maxd. Skipped unless both
/// `MAX_INTEGRATION_URL` and `MAX_INTEGRATION_TOKEN` are set, so CI without
/// a running engine stays green.
final class MaxClientIntegrationTests: XCTestCase {

    private func makeClient() throws -> MaxClient {
        guard let urlString = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let url = URL(string: urlString),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        return MaxClient(
            baseURL: url, deviceToken: token, session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    func testFullConversationAgainstRealMaxd() async throws {
        let client = try makeClient()

        let health = try await client.health()
        XCTAssertEqual(health.status, "ok")

        let version = try await client.serverInfo()
        XCTAssertEqual(version.apiVersion, ClientVersion.current.apiVersion)

        let conversation = try await client.createConversation(title: "MaxKit integration")
        let run = try await client.sendMessage(conversationID: conversation.id, text: "Say hi.")
        XCTAssertFalse(run.runID.isEmpty)

        var sawText = false
        var sawTerminal = false
        for try await event in client.events(runID: run.runID) {
            switch event {
            case .textDelta:
                sawText = true
            case .done:
                sawTerminal = true
            case .error(let code, let message, _):
                XCTFail("run failed with \(code): \(message)")
            case .started, .toolCall, .recoveryStep, .usage, .approvalRequested, .approvalResolved,
                .toolStep, .stepRefused, .secretRequested, .secretResolved, .helpRequested,
                .helpResolved:
                break
            }
        }
        XCTAssertTrue(sawTerminal)

        let messages = try await client.messages(conversationID: conversation.id)
        XCTAssertTrue(messages.contains { $0.role == "user" && $0.text == "Say hi." })
        if sawText {
            XCTAssertTrue(messages.contains { $0.role == "assistant" })
        }
    }
}
