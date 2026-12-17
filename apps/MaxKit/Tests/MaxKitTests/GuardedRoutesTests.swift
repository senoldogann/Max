import Foundation
import Synchronization
import XCTest
@testable import MaxKit

/// Task 526: the guarded-routes list the engine's contract gate reads from
/// HEAD. The gate calls a route added at the same API version compatible for
/// this app against an older engine only when the list names it with a
/// capability on `GET /v1/version`; this file is what makes that true. Per
/// entry, the one client method that builds the route's request is called
/// with a version answer that lacks the capability and must throw
/// `EngineCapabilityMissing` naming it, with no request sent; with the
/// capability the same call must reach the route. A listed route with no
/// call below fails, so the list cannot claim a guard the build does not have.
final class GuardedRoutesTests: XCTestCase {

    private struct Entry: Decodable {
        let route: String
        let capability: String
    }

    /// One guarded route's client call: the request key the engine sees
    /// ("PUT /v1/schedules/hold") and the client method that builds it.
    private struct GuardedCall {
        let request: String
        let call: @Sendable (MaxClient, VersionOut) async throws -> Void
    }

    /// A lesson id in the shape the engine accepts (32 hex digits).
    private static let lesson = String(repeating: "a", count: 32)

    /// The client call per listed route. A new entry adds its case here.
    private static func call(for route: String) -> GuardedCall? {
        switch route {
        case "GET /v1/settings/daily-ideas":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.dailyIdeaNotifications(engine: engine)
            }
        case "PUT /v1/settings/daily-ideas":
            return GuardedCall(request: route) { client, engine in
                try await client.setDailyIdeaNotifications(true, engine: engine)
            }
        case "GET /v1/schedules/hold":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.schedulerHold(engine: engine)
            }
        case "PUT /v1/schedules/hold":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setSchedulerHold(paused: true, engine: engine)
            }
        case "GET /v1/browser-teach":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.browserTeachState(engine: engine)
            }
        case "POST /v1/browser-teach/start":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.startBrowserTeach(engine: engine)
            }
        case "POST /v1/browser-teach/stop":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.stopBrowserTeach(lessonID: Self.lesson, engine: engine)
            }
        case "POST /v1/browser-teach/discard":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.discardBrowserTeach(lessonID: Self.lesson, engine: engine)
            }
        case "POST /v1/browser-teach/save":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.saveBrowserTeach(lessonID: Self.lesson, name: "lesson", engine: engine)
            }
        case "GET /v1/media/{media_id}":
            return GuardedCall(request: "GET /v1/media/abc123") { client, engine in
                _ = try await client.cardPicture(id: "abc123", engine: engine)
            }
        case "POST /v1/browser/import-chrome":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.importChromeSignIns(engine: engine)
            }
        case "POST /v1/browser/sign-in-window":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.openSignInWindow(engine: engine)
            }
        case "POST /v1/runs/{run_id}/resume":
            // The engine sees the filled-in path, not the route template.
            return GuardedCall(request: "POST /v1/runs/run-old/resume") { client, engine in
                _ = try await client.resumeRun(id: "run-old", engine: engine)
            }
        case "GET /v1/privacy":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.privacySummary(engine: engine)
            }
        case "GET /v1/privacy/export":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.exportArchive(engine: engine)
            }
        case "POST /v1/privacy/erase":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.eraseAllData(confirm: "erase", proof: nil, engine: engine)
            }
        case "PUT /v1/devices/me/live-activity-start-token":
            return GuardedCall(request: route) { client, engine in
                try await client.registerLiveActivityStartToken(
                    hexToken: "ab", environment: .sandbox, engine: engine)
            }
        case "DELETE /v1/devices/me/live-activity-start-token":
            return GuardedCall(request: route) { client, engine in
                try await client.clearLiveActivityStartToken(engine: engine)
            }
        case "PUT /v1/runs/{run_id}/live-activity-token":
            return GuardedCall(request: "PUT /v1/runs/run-old/live-activity-token") { client, engine in
                try await client.registerLiveActivityToken(
                    runID: "run-old", hexToken: "ab", environment: .sandbox, engine: engine)
            }
        case "GET /v1/runs/{run_id}/steps":
            return GuardedCall(request: "GET /v1/runs/run-old/steps") { client, engine in
                _ = try await client.listRunSteps(runID: "run-old", engine: engine)
            }
        case "GET /v1/settings/instant-commands":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.instantCommands(engine: engine)
            }
        case "PUT /v1/settings/instant-commands":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setInstantCommands(false, engine: engine)
            }
        case "GET /v1/privacy/chrome-history":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.chromeHistoryStatus(engine: engine)
            }
        case "DELETE /v1/privacy/chrome-history":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.deleteChromeHistory(engine: engine)
            }
        case "PUT /v1/privacy/chrome-history/consent":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setChromeHistoryConsent(enabled: true, engine: engine)
            }
        case "POST /v1/privacy/chrome-history/import":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.importChromeHistory(engine: engine)
            }
        case "POST /v1/permissions/request":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.requestPermission(.calendar, engine: engine)
            }
        case "GET /v1/library":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.library(limit: 1, engine: engine)
            }
        case "GET /v1/attachments/{attachment_id}/thumbnail":
            return GuardedCall(
                request: "GET /v1/attachments/abc123/thumbnail"
            ) { client, engine in
                _ = try await client.attachmentThumbnailData(
                    id: "abc123", size: .small, engine: engine
                )
            }
        case "POST /v1/schedules/{schedule_id}/run":
            // The engine sees the filled-in path, not the route template.
            return GuardedCall(request: "POST /v1/schedules/schedule-1/run") { client, engine in
                _ = try await client.runScheduleNow(id: "schedule-1", engine: engine)
            }
        case "GET /v1/schedules/{schedule_id}/runs":
            return GuardedCall(request: "GET /v1/schedules/schedule-1/runs") { client, engine in
                _ = try await client.scheduleRuns(id: "schedule-1", engine: engine)
            }
        case "GET /v1/turn-location":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.turnLocationSetting(engine: engine)
            }
        case "PUT /v1/turn-location":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setTurnLocation(enabled: true, engine: engine)
            }
        case "PUT /v1/conversations/{conversation_id}/located-messages/{message_id}":
            return GuardedCall(
                request: "PUT /v1/conversations/chat-old/located-messages/"
                    + "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
            ) { client, engine in
                _ = try await client.sendLocatedMessage(
                    conversationID: "chat-old", text: "Hi",
                    messageID: UUID(uuidString: "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA")!,
                    location: TurnLocation(latitude: 65.01, longitude: 25.47),
                    replyTo: nil, engine: engine
                )
            }
        case "GET /v1/needs-you":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.needsYou(engine: engine)
            }
        case "GET /v1/memory-changes":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.memoryChanges(limit: 1, before: nil, engine: engine)
            }
        case "GET /v1/push-preferences":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.pushPreferences(engine: engine)
            }
        case "PUT /v1/push-preferences/{kind}":
            return GuardedCall(request: "PUT /v1/push-preferences/blocked") { client, engine in
                _ = try await client.setPushPreference(kind: .blocked, enabled: false, engine: engine)
            }
        case "DELETE /v1/policy/site-rules/{scheme}/{host}":
            return GuardedCall(request: "DELETE /v1/policy/site-rules/https/example.com") { client, engine in
                let rule = SiteRule(scheme: "https", host: "example.com")
                _ = try await client.removeSiteRule(rule, revision: 1, engine: engine)
            }
        case "PATCH /v1/policy/never-ask":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setNeverAsk(false, revision: 1, proof: nil, engine: engine)
            }
        case "GET /v1/providers/{provider_id}/models":
            return GuardedCall(request: "GET /v1/providers/claude-subscription/models") {
                client, engine in
                _ = try await client.providerModels(
                    providerID: "claude-subscription", engine: engine
                )
            }
        case "GET /v1/settings/claude-choice":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.claudeChoice(engine: engine)
            }
        case "PUT /v1/settings/claude-choice":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.saveClaudeChoice(
                    EngineSettings(claudeModel: "haiku", claudeEffort: .low), engine: engine
                )
            }
        case "GET /v1/feed/prompt":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.feedPrompt(engine: engine)
            }
        case "PUT /v1/feed/prompt":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.setFeedPrompt("News", engine: engine)
            }
        case "POST /v1/feed/generate":
            return GuardedCall(request: route) { client, engine in
                _ = try await client.generateFeedPost(engine: engine)
            }
        case "GET /v1/message-drafts/{draft_id}":
            return GuardedCall(request: "GET /v1/message-drafts/draft-1") { client, engine in
                _ = try await client.messageDraft(id: "draft-1", engine: engine)
            }
        case "POST /v1/message-drafts/{draft_id}/send":
            return GuardedCall(request: "POST /v1/message-drafts/draft-1/send") { client, engine in
                _ = try await client.sendMessageDraft(
                    id: "draft-1", revision: "rev-1", engine: engine
                )
            }
        case "PUT /v1/message-drafts/{draft_id}":
            return GuardedCall(request: "PUT /v1/message-drafts/draft-1") { client, engine in
                _ = try await client.editMessageDraft(id: "draft-1", text: "Hi", engine: engine)
            }
        case "DELETE /v1/message-drafts/{draft_id}":
            return GuardedCall(request: "DELETE /v1/message-drafts/draft-1") { client, engine in
                _ = try await client.discardMessageDraft(id: "draft-1", engine: engine)
            }
        default:
            return nil
        }
    }

    /// The route exists on older engines, but sending its new field is guarded.
    func testPinWritesOnlyWhenListed() async throws {
        let (client, host) = RefusingEngine.makeClient()
        defer { RefusingEngine.release(host: host) }
        do {
            _ = try await client.setPinned(id: "chat-1", pinned: true, engine: Self.version(listing: nil))
            XCTFail("Pin accepted without the feature")
        } catch let missing as EngineCapabilityMissing {
            XCTAssertEqual(missing.capability, "conversation_pinning")
        }
        XCTAssertTrue(RefusingEngine.requests(host: host).isEmpty)
        let engine = try Self.version(listing: "conversation_pinning")
        _ = try? await client.setPinned(id: "chat-1", pinned: true, engine: engine)
        XCTAssertEqual(RefusingEngine.requests(host: host), ["PATCH /v1/conversations/chat-1"])
    }

    /// Task 870: a kind beyond Calendar and Reminders is never sent to
    /// an engine that lists only `permission_request`; with
    /// `permission_request_all` the same call reaches the route.
    func testNewPermissionKindsNeedPermissionRequestAll() async throws {
        let (client, host) = RefusingEngine.makeClient()
        defer { RefusingEngine.release(host: host) }
        let older = try Self.version(listing: "permission_request")
        do {
            _ = try await client.requestPermission(
                .automation, bundleID: "com.apple.MobileSMS", engine: older
            )
            XCTFail("Automation accepted without permission_request_all")
        } catch let missing as EngineCapabilityMissing {
            XCTAssertEqual(missing.capability, "permission_request_all")
        }
        XCTAssertTrue(RefusingEngine.requests(host: host).isEmpty)
        let current = try Self.version(listing: "permission_request_all")
        _ = try? await client.requestPermission(
            .automation, bundleID: "com.apple.MobileSMS", engine: current
        )
        XCTAssertEqual(
            RefusingEngine.requests(host: host), ["POST /v1/permissions/request"]
        )
    }

    private func entries() throws -> [Entry] {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: "guarded-routes", withExtension: "json")
        )
        return try JSONDecoder().decode([Entry].self, from: Data(contentsOf: url))
    }

    func testEveryListedRouteHasACheck() throws {
        for entry in try entries() where Self.call(for: entry.route) == nil {
            XCTFail("guarded-routes.json lists \(entry.route) with no client call in GuardedRoutesTests")
        }
    }

    func testNoListedRouteIsRequestedWithoutItsCapability() async throws {
        for entry in try entries() {
            let check = try XCTUnwrap(Self.call(for: entry.route), entry.route)
            let (client, host) = RefusingEngine.makeClient()
            defer { RefusingEngine.release(host: host) }
            let engine = try Self.version(listing: nil)
            do {
                try await check.call(client, engine)
                XCTFail("\(entry.route) returned without \(entry.capability)")
            } catch let missing as EngineCapabilityMissing {
                XCTAssertEqual(missing.capability, entry.capability, entry.route)
            } catch {
                XCTFail("\(entry.route) failed with \(error), not a missing capability")
            }
            XCTAssertEqual(RefusingEngine.requests(host: host), [], entry.route)
        }
    }

    /// The same call with the capability reaches the route, so the check
    /// above guards the request the entry names and not some other one.
    func testEveryListedRouteIsRequestedWithItsCapability() async throws {
        for entry in try entries() {
            let check = try XCTUnwrap(Self.call(for: entry.route), entry.route)
            let (client, host) = RefusingEngine.makeClient()
            defer { RefusingEngine.release(host: host) }
            let engine = try Self.version(listing: entry.capability)
            do {
                try await check.call(client, engine)
            } catch is EngineCapabilityMissing {
                XCTFail("\(entry.route) refused although the engine reports \(entry.capability)")
            } catch {
                // The refusing engine answers 500; the request is what counts.
            }
            XCTAssertTrue(
                RefusingEngine.requests(host: host).contains(check.request),
                "\(entry.route) was not requested with \(entry.capability)"
            )
        }
    }

    /// A version answer that reports `capability`, or none when nil: a name
    /// this build knows as a feature goes into `features`, any other name is
    /// a boolean on the answer itself, which is how the gate reads it.
    private static func version(listing capability: String?) throws -> VersionOut {
        var answer: [String: Any] = [
            "api_version": 3, "engine_version": "0.1.0", "chat_queue": false,
            "features": [String](),
        ]
        if let capability {
            if EngineFeature(rawValue: capability) != nil {
                answer["features"] = [capability]
            } else {
                answer[capability] = true
            }
        }
        let data = try JSONSerialization.data(withJSONObject: answer)
        return try JSONDecoder().decode(VersionOut.self, from: data)
    }
}

/// An engine that records every request's method and path and answers each
/// with a 500 at once, so a call that should not have been sent shows in the
/// record instead of hanging the test. One host per client, so tests that
/// run in parallel never see each other's requests.
final class RefusingEngine: URLProtocol {
    private static let records = Mutex<[String: [String]]>([:])

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let key = "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")"
        let host = request.url?.host() ?? ""
        Self.records.withLock { $0[host, default: []].append(key) }
        guard
            let url = request.url,
            let response = HTTPURLResponse(
                url: url, statusCode: 500, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(#"{"detail":"refused"}"#.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    static func makeClient() -> (client: MaxClient, host: String) {
        let host = "refusing-\(UUID().uuidString.lowercased()).test"
        records.withLock { $0[host] = [] }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [RefusingEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        return (client, host)
    }

    static func requests(host: String) -> [String] {
        records.withLock { $0[host] ?? [] }
    }

    static func release(host: String) {
        records.withLock { $0[host] = nil }
    }
}
