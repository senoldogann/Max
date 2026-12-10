import Foundation

private struct CreateConversationRequest: Encodable {
    var title: String?
}

private struct CreateMessageRequest: Encodable {
    var text: String
}

private struct RenameConversationRequest: Encodable {
    var title: String
}

private struct ApprovalDecisionRequest: Encodable {
    var allow: Bool
}

private struct ApprovalModeRequest: Encodable {
    var approvalMode: ApprovalMode

    enum CodingKeys: String, CodingKey {
        case approvalMode = "approval_mode"
    }
}

private struct WriteMemoryRequest: Encodable {
    var content: String
    var baseSHA256: String

    enum CodingKeys: String, CodingKey {
        case content
        case baseSHA256 = "base_sha256"
    }
}

/// The engine's answer to a stop-everything call.
private struct StoppedRunsOut: Decodable {
    var stopped: [String]
}

/// A thin actor adapter over `URLSession` for the maxd REST and SSE API.
///
/// The device token is sent as `Authorization: Bearer <token>` on every
/// request; it is never logged.
public actor MaxClient {
    private let baseURL: URL
    private let deviceToken: String
    let session: URLSession
    private let decoder = JSONDecoder()

    /// Maximum number of times the event stream is (re)opened.
    public static let maxEventAttempts = 5

    public init(baseURL: URL, deviceToken: String, session: URLSession) {
        self.baseURL = baseURL
        self.deviceToken = deviceToken
        self.session = session
    }

    /// Reuses the existing device-authenticated browser stream for an explicit chat view.
    public func makeChatLiveView() async -> LiveViewModel? {
        guard let webSocketURL = liveWebSocketBaseURL(from: baseURL) else { return nil }
        return await LiveViewModel(
            client: LiveClient(session: session), baseURL: webSocketURL, token: deviceToken,
            maxWidth: 1280, maxHeight: 800
        )
    }

    /// The desktop stream on its own connection, so switching between
    /// Browser and Desktop stops one stream without touching the other.
    /// Nothing is captured until the model's view appears and starts it.
    public func makeDesktopLiveView() async -> DesktopLiveViewModel? {
        guard let webSocketURL = liveWebSocketBaseURL(from: baseURL) else { return nil }
        return await DesktopLiveViewModel(
            client: LiveClient(session: session), baseURL: webSocketURL, token: deviceToken,
            maxWidth: 1280, maxHeight: 800
        )
    }

    // MARK: - REST

    public func health() async throws -> HealthOut {
        try await perform(.get, path: "v1/health")
    }

    /// The engine's API and engine versions, read before the chat opens so a
    /// version mismatch shows an update message instead of a bare error.
    public func serverInfo() async throws -> VersionOut {
        try await perform(.get, path: "v1/version")
    }

    public func permissions() async throws -> Permissions {
        try await perform(.get, path: "v1/permissions")
    }

    public func createConversation(title: String?) async throws -> ConversationOut {
        try await perform(
            .post, path: "v1/conversations", body: CreateConversationRequest(title: title)
        )
    }

    /// The conversations, newest activity first.
    ///
    /// A non-empty `query` filters by the title and the message text, without regard
    /// to case; nil or a blank query is the whole list.
    public func conversations(query: String?) async throws -> [ConversationOut] {
        let items = query.map { [URLQueryItem(name: "query", value: $0)] } ?? []
        return try await perform(.get, path: "v1/conversations", query: items)
    }

    /// Renames one conversation. maxd strips the title and answers 422 unless it is
    /// 1 to 120 characters, and 404 for an unknown id.
    public func renameConversation(id: String, title: String) async throws -> ConversationOut {
        try await perform(
            .patch, path: "v1/conversations/\(id)", body: RenameConversationRequest(title: title)
        )
    }

    public func messages(conversationID: String) async throws -> [MessageOut] {
        try await perform(.get, path: "v1/conversations/\(conversationID)/messages")
    }

    public func sendMessage(conversationID: String, text: String) async throws -> CreatedRun {
        try await perform(
            .post,
            path: "v1/conversations/\(conversationID)/messages",
            body: CreateMessageRequest(text: text)
        )
    }

    /// Sets how risky actions run in one conversation and returns it as maxd
    /// stored it. maxd answers 404 for an unknown id.
    public func setApprovalMode(
        conversationID: String, mode: ApprovalMode
    ) async throws -> ConversationOut {
        try await perform(
            .patch,
            path: "v1/conversations/\(conversationID)",
            body: ApprovalModeRequest(approvalMode: mode)
        )
    }

    // MARK: - Approvals

    /// The approvals in one status, newest first. maxd takes a limit of 1 to 100.
    public func listApprovals(status: ApprovalStatus, limit: Int) async throws -> [Approval] {
        try await perform(
            .get,
            path: "v1/approvals",
            query: [
                URLQueryItem(name: "status", value: status.rawValue),
                URLQueryItem(name: "limit", value: String(limit)),
            ]
        )
    }

    /// Allows or denies one pending approval. maxd answers 409 when the
    /// approval is no longer pending or its run has ended.
    public func decideApproval(id: String, allow: Bool) async throws -> Approval {
        try await perform(
            .post,
            path: "v1/approvals/\(id)/decision",
            body: ApprovalDecisionRequest(allow: allow)
        )
    }

    // MARK: - Goals and schedules

    public func listGoals() async throws -> [Goal] {
        try await perform(.get, path: "v1/goals")
    }

    public func createGoal(_ spec: GoalSpec) async throws -> Goal {
        try await perform(.post, path: "v1/goals", body: spec)
    }

    public func updateGoal(id: String, _ patch: GoalPatch) async throws -> Goal {
        try await perform(.patch, path: "v1/goals/\(id)", body: patch)
    }

    /// Deletes a goal. maxd answers 204 with no body; a goal with schedules
    /// fails with 409 until its schedules are unlinked or removed.
    public func deleteGoal(id: String) async throws {
        let request = try authorizedRequest(method: .delete, path: "v1/goals/\(id)", query: [])
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }

    public func listSchedules() async throws -> [Schedule] {
        try await perform(.get, path: "v1/schedules")
    }

    public func createSchedule(_ spec: ScheduleSpec) async throws -> Schedule {
        try await perform(.post, path: "v1/schedules", body: spec)
    }

    public func updateSchedule(id: String, _ patch: SchedulePatch) async throws -> Schedule {
        try await perform(.patch, path: "v1/schedules/\(id)", body: patch)
    }

    /// Deletes a schedule. maxd answers 204 with no body.
    public func deleteSchedule(id: String) async throws {
        let request = try authorizedRequest(method: .delete, path: "v1/schedules/\(id)", query: [])
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }

    // MARK: - Activity

    /// The newest activity rows, newest first. The engine caps `limit` at 200.
    public func listActivity(limit: Int) async throws -> [ActivityItem] {
        try await perform(
            .get,
            path: "v1/activity",
            query: [URLQueryItem(name: "limit", value: String(limit))]
        )
    }

    // MARK: - Feed and ideas

    /// The finished scheduled runs, newest first. The engine caps `limit`
    /// at 200.
    public func feed(limit: Int) async throws -> [FeedItem] {
        try await perform(
            .get,
            path: "v1/feed",
            query: [URLQueryItem(name: "limit", value: String(limit))]
        )
    }

    /// Max's open suggestions.
    public func ideas() async throws -> [Idea] {
        try await perform(.get, path: "v1/ideas")
    }

    /// Starts or joins an idea generation run and returns its id. The new
    /// batch is published only once the run ends; follow it over `events`.
    public func refreshIdeas() async throws -> String {
        let created: CreatedRun = try await perform(.post, path: "v1/ideas/refresh", query: [])
        return created.runID
    }

    /// Accepts one idea: a chat idea starts its conversation, a schedule
    /// idea is saved disabled with `ask_risky`. maxd answers 404 for an
    /// unknown id.
    public func acceptIdea(id: String) async throws -> AcceptedIdea {
        try await perform(.post, path: "v1/ideas/\(id)/accept", query: [])
    }

    /// Dismisses one idea. maxd answers 204 with no body, and 404 for an
    /// unknown id.
    public func dismissIdea(id: String) async throws {
        let request = try authorizedRequest(
            method: .post, path: "v1/ideas/\(id)/dismiss", query: []
        )
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }

    // MARK: - Soul and Memory

    public func readMemory(file: MemoryDocumentFile) async throws -> MemoryDocument {
        try await perform(.get, path: "v1/memory/\(file.rawValue)")
    }

    public func writeMemory(
        file: MemoryDocumentFile, content: String, baseSHA256: String
    ) async throws -> MemoryDocument {
        try await perform(
            .put, path: "v1/memory/\(file.rawValue)",
            body: WriteMemoryRequest(content: content, baseSHA256: baseSHA256)
        )
    }

    // MARK: - Run control

    /// The runs that have not finished yet, oldest first.
    public func listActiveRuns() async throws -> [ActiveRun] {
        try await perform(.get, path: "v1/runs/active")
    }

    /// Stops one run. maxd answers 204 with no body; an unknown id is 404 and
    /// a run that already finished is 409, both as `MaxClientError.http`.
    public func stopRun(id: String) async throws {
        let request = try authorizedRequest(method: .post, path: "v1/runs/\(id)/stop", query: [])
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }

    /// Stops every run in flight and returns the ids that stopped. An empty
    /// list means nothing was running, which is not an error.
    public func stopAllRuns() async throws -> [String] {
        let stopped: StoppedRunsOut = try await perform(.post, path: "v1/runs/stop", query: [])
        return stopped.stopped
    }

    // MARK: - Run events (SSE)

    /// Streams the events of a run, resuming from `Last-Event-ID` when the
    /// connection drops. Retries with backoff up to `maxEventAttempts`
    /// times, then throws the last error. Finishes after a `done` or
    /// `error` event.
    public nonisolated func events(runID: String) -> AsyncThrowingStream<RunEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    try await self.streamEvents(runID: runID, continuation: continuation)
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    // MARK: - Private

    enum Method: String {
        case get = "GET"
        case post = "POST"
        case patch = "PATCH"
        case put = "PUT"
        case delete = "DELETE"
    }

    func perform<T: Decodable>(_ method: Method, path: String) async throws -> T {
        try await perform(method, path: path, query: [])
    }

    func perform<T: Decodable>(
        _ method: Method, path: String, query: [URLQueryItem]
    ) async throws -> T {
        let request = try authorizedRequest(method: method, path: path, query: query)
        return try await send(request)
    }

    func perform<T: Decodable, B: Encodable>(
        _ method: Method, path: String, body: B
    ) async throws -> T {
        var request = try authorizedRequest(method: method, path: path, query: [])
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        return try await send(request)
    }

    private func send<T: Decodable>(_ request: URLRequest) async throws -> T {
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw MaxClientError.decodingFailed(error.localizedDescription)
        }
    }

    /// Builds a request for one route. A URL that does not parse, or a query that
    /// makes it invalid, throws instead of quietly sending a different URL.
    func authorizedRequest(
        method: Method, path: String, query: [URLQueryItem]
    ) throws -> URLRequest {
        guard var components = URLComponents(
            url: baseURL.appendingPathComponent(path),
            resolvingAgainstBaseURL: false
        ) else {
            throw MaxClientError.invalidURL(path: path)
        }
        if !query.isEmpty {
            components.queryItems = query
        }
        guard let url = components.url else {
            throw MaxClientError.invalidURL(path: path)
        }
        var request = URLRequest(url: url)
        request.httpMethod = method.rawValue
        request.setValue("Bearer \(deviceToken)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        return request
    }

    func check(response: URLResponse, body: Data) throws {
        guard let http = response as? HTTPURLResponse else {
            throw MaxClientError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            let text = String(decoding: body, as: UTF8.self)
            throw MaxClientError.http(statusCode: http.statusCode, body: text)
        }
    }

    private func streamEvents(
        runID: String, continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws {
        var lastEventID: String?
        var lastError: (any Error)?
        for attempt in 1...Self.maxEventAttempts {
            do {
                let outcome = try await openStream(
                    runID: runID, lastEventID: lastEventID, continuation: continuation
                )
                lastEventID = outcome.lastEventID
                if outcome.finished {
                    return
                }
            } catch let error as MaxClientError where !Self.isRetryable(error) {
                throw error
            } catch {
                lastError = error
            }
            if attempt < Self.maxEventAttempts {
                try await backoff(attempt: attempt)
            }
        }
        throw lastError ?? MaxClientError.streamEndedEarly(runID: runID, lastEventID: lastEventID)
    }

    /// Server errors and dropped connections are retried; a rejected request
    /// (4xx) or an event that does not decode would fail the same way again.
    private static func isRetryable(_ error: MaxClientError) -> Bool {
        switch error {
        case .http(let statusCode, _): return statusCode >= 500
        case .invalidResponse, .streamEndedEarly: return true
        case .invalidURL, .decodingFailed: return false
        }
    }

    private struct StreamOutcome {
        var finished: Bool
        var lastEventID: String?
    }

    /// Opens one SSE connection. Reports whether a terminal event ended the
    /// run and the last frame id seen, so the next attempt can resume.
    private func openStream(
        runID: String,
        lastEventID: String?,
        continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws -> StreamOutcome {
        var request = URLRequest(url: baseURL.appendingPathComponent("v1/runs/\(runID)/events"))
        request.setValue("Bearer \(deviceToken)", forHTTPHeaderField: "Authorization")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        if let lastEventID {
            request.setValue(lastEventID, forHTTPHeaderField: "Last-Event-ID")
        }
        let (bytes, response) = try await session.bytes(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw MaxClientError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            var body = Data()
            for try await byte in bytes {
                body.append(byte)
            }
            throw MaxClientError.http(
                statusCode: http.statusCode,
                body: String(decoding: body, as: UTF8.self)
            )
        }
        // Feed raw bytes line by line: `AsyncBytes.lines` drops the blank
        // lines that end SSE frames, so no frame would ever dispatch.
        var parser = SSEParser()
        var seenID = lastEventID
        var line = Data()
        for try await byte in bytes {
            line.append(byte)
            guard byte == 0x0A else { continue }
            let frames = parser.feed(line)
            line.removeAll(keepingCapacity: true)
            for frame in frames {
                seenID = frame.id ?? seenID
                let event = try decodeEvent(frame)
                continuation.yield(event)
                if event.isTerminal {
                    continuation.finish()
                    return StreamOutcome(finished: true, lastEventID: seenID)
                }
            }
        }
        return StreamOutcome(finished: false, lastEventID: seenID)
    }

    private func decodeEvent(_ frame: SSEFrame) throws -> RunEvent {
        do {
            return try decoder.decode(RunEvent.self, from: Data(frame.data.utf8))
        } catch {
            throw MaxClientError.decodingFailed(error.localizedDescription)
        }
    }

    private func backoff(attempt: Int) async throws {
        let milliseconds = min(250 * (1 << attempt), 4000)
        try await Task.sleep(for: .milliseconds(milliseconds))
    }
}
