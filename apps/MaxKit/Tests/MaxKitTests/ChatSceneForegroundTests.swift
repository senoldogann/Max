import Foundation
import XCTest
@testable import MaxKit

/// Task 497: a reconnect can outlive the scene phase captured by its root view.
@MainActor
final class ChatSceneForegroundTests: DeletedChatTestCase {
    func testReplacementThatStartsOfflinePollsAfterSceneBecomesActiveDuringReconnect() async throws {
        let (old, store) = try makeSession()
        let replacement = makeSuccessor(of: old, store: store)
        let scene = ChatSceneForeground()
        let resume = AsyncStream<Void>.makeStream()
        let reconnect = Task {
            // The root started the reconnect while inactive, then waited on
            // the candidate. A captured false flag here would stop the new
            // chat's watch even after this accepted active observation.
            for await _ in resume.stream { break }
            old.stopWatching()
            _ = await scene.start(replacement)
        }
        defer {
            resume.continuation.finish()
            reconnect.cancel()
        }

        scene.sceneChanged(isActive: true)
        _ = resume.continuation.yield()
        try await held("GET /v1/version").fail(.notConnectedToInternet)
        try await held("GET /v1/conversations").fail(.notConnectedToInternet)
        await settle(reconnect, "the offline replacement finished starting")

        XCTAssertEqual(replacement.connectionState, .lost)
        XCTAssertTrue(replacement.isForegroundActive)
        // No second phase change: this authenticated request must come
        // from the replacement's watch, not another call to start().
        let watch = try await held("GET /v1/version")
        watch.answer(versionJSON)
    }

    func testFirstStartUsesAPhaseObservationThatArrivesWhileItWaits() async throws {
        let (session, _) = try makeSession()
        let scene = ChatSceneForeground()
        let starting = Task { _ = await scene.start(session) }
        let version = try await held("GET /v1/version")
        XCTAssertFalse(session.isForegroundActive)

        scene.sceneChanged(isActive: true)
        XCTAssertTrue(session.isForegroundActive)
        version.fail(.notConnectedToInternet)
        try await held("GET /v1/conversations").fail(.notConnectedToInternet)
        await settle(starting, "the offline first start completed")

        XCTAssertEqual(session.connectionState, .lost)
        let watch = try await held("GET /v1/version")
        watch.answer(versionJSON)
    }

    func testReplacementInheritsAnInactiveObservationMadeDuringReconnect() async throws {
        let (old, store) = try makeSession()
        let replacement = makeSuccessor(of: old, store: store)
        replacement.watchInterval = .milliseconds(10)
        let scene = ChatSceneForeground()
        scene.sceneChanged(isActive: true)

        let resume = AsyncStream<Void>.makeStream()
        let reconnect = Task {
            for await _ in resume.stream { break }
            old.stopWatching()
            _ = await scene.start(replacement)
        }
        defer {
            resume.continuation.finish()
            reconnect.cancel()
        }

        scene.sceneChanged(isActive: false)
        _ = resume.continuation.yield()
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations").answer("[]")
        await settle(reconnect, "the background replacement finished starting")

        XCTAssertFalse(replacement.isForegroundActive)
        XCTAssertNil(replacement.changePollTask, "no immediate foreground change check")
        scene.sceneChanged(isActive: true)
        XCTAssertTrue(replacement.isForegroundActive)
        let watch = try await held("GET /v1/version")
        watch.answer(versionJSON)
    }
}
