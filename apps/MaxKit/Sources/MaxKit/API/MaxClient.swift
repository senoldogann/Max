import CryptoKit
import Foundation

private struct CreateConversationRequest: Encodable {
    var title: String?
}

/// The create-message body. `reply_to` and `source` are left out when
/// nil: a message that replies to nothing, or one sent to an engine
/// whose version answer does not report `message_source` (task 691),
/// sends the same bytes as before either field existed.
struct CreateMessageRequest: Encodable, Equatable {
    var text: String
    var replyTo: ReplyToIn? = nil
    var source: MessageSource? = nil

    enum CodingKeys: String, CodingKey {
        case text
        case replyTo = "reply_to"
        case source
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(text, forKey: .text)
        try container.encodeIfPresent(replyTo, forKey: .replyTo)
        try container.encodeIfPresent(source, forKey: .source)
    }
}

private struct RenameConversationRequest: Encodable {
    var title: String
}

/// The decision body. Nil fields send nothing at all: a device with
/// no proof key decides by bearer, and `scope` rides only an allow on
/// a card that offered it (`approvalDecisionScope`, task 392), so a
/// decision against an older engine is byte-identical to before.
struct ApprovalDecisionRequest: Encodable, Equatable {
    var allow: Bool
    var scope: ApprovalScope?
    var proof: DeviceProof?
    /// True only, never false: the key is absent unless the owner
    /// chose always-allow for the offered site and the engine listed
    /// the `always_allow_site` feature, so an older engine whose
    /// decision body forbids unknown fields never receives it
    /// (task 246).
    var alwaysAllowSite: Bool?

    enum CodingKeys: String, CodingKey {
        case allow
        case scope
        case proof
        case alwaysAllowSite = "always_allow_site"
    }
}

/// The create body: the spec's own fields with the device `proof`
/// beside them (task 215) and the create's intent `id` (task 761). Nil
/// sends no field: every Ask Risky create has no proof, and an engine
/// without `schedule_create_id` gets no intent.
private struct ScheduleCreateRequest: Encodable {
    var spec: ScheduleSpec
    var proof: DeviceProof?
    var intent: UUID?

    private enum ExtraKey: String, CodingKey {
        case proof
        case id
    }

    func encode(to encoder: Encoder) throws {
        try spec.encode(to: encoder)
        var container = encoder.container(keyedBy: ExtraKey.self)
        try container.encodeIfPresent(proof, forKey: .proof)
        try container.encodeIfPresent(intent?.uuidString.lowercased(), forKey: .id)
    }
}

/// The patch body: the patch's own fields with the device `proof`
/// beside them (task 278). Nil sends no field, which is every edit
/// maxd does not ask proof for.
private struct SchedulePatchRequest: Encodable {
    var patch: SchedulePatch
    var proof: DeviceProof?

    private enum ProofKey: String, CodingKey {
        case proof
    }

    func encode(to encoder: Encoder) throws {
        try patch.encode(to: encoder)
        var container = encoder.container(keyedBy: ProofKey.self)
        try container.encodeIfPresent(proof, forKey: .proof)
    }
}

private struct ApprovalModeRequest: Encodable {
    var approvalMode: ApprovalMode
    /// Nil sends no field at all: tightening needs no proof.
    var proof: DeviceProof?

    enum CodingKeys: String, CodingKey {
        case approvalMode = "approval_mode"
        case proof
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
    // Internal, not private: the transport and event-stream extensions in
    // MaxClient+Transport.swift and MaxClient+Events.swift use them.
    let baseURL: URL
    let deviceToken: String
    let session: URLSession
    let decoder = JSONDecoder()
    /// The diagnostics trail every call records into. The apps pass the
    /// shared log; tests pass one of their own, so a test trail never
    /// mixes with the app's.
    public nonisolated let diagnostics: DiagnosticsLog
    /// Waits between two reconnects of the event stream.
    let eventBackoffSleep: @Sendable (Duration) async throws -> Void

    /// The endpoint this client talks to, as a name a screen can follow
    /// to tell a reconnect onto another endpoint from the same one
    /// (`ConnectionKey`). Reads only a constant, so it is nonisolated.
    public nonisolated var endpoint: String { baseURL.absoluteString }

    /// The pairing this client speaks for, as a hash of endpoint
    /// and token (the token itself is never stored): a re-pair or
    /// a replaced local token is a new generation even at the
    /// same endpoint, and state verified through the old pairing
    /// must not carry over, while another client instance for
    /// the same pairing (the Mac settings pane builds its own)
    /// shares it (task 937). Reads only a constant, so it is
    /// nonisolated.
    public nonisolated let connectionGeneration: String

    /// Maximum number of times in a row the event stream is (re)opened
    /// without a new event arriving; a connection that delivered one
    /// starts the count again.
    public static let maxEventAttempts = 5

    /// How long a REST read may wait for data before it fails, instead of
    /// the system's 60 seconds: a stalled engine then shows as offline
    /// within two watch polls. Writes and the event stream keep the
    /// system timeout, since a run's events can be minutes apart.
    public static let readTimeout: TimeInterval = 15

    /// How long the export archive may take: it reads every chat of a long
    /// history and can be several megabytes over the tailnet.
    public static let downloadTimeout: TimeInterval = 120

    public init(
        baseURL: URL, deviceToken: String, session: URLSession, diagnostics: DiagnosticsLog
    ) {
        self.init(
            baseURL: baseURL, deviceToken: deviceToken, session: session, diagnostics: diagnostics,
            eventBackoffSleep: { try await Task.sleep(for: $0) }
        )
    }

    /// `eventBackoffSleep` is how the event stream waits between two
    /// reconnects; the public initializer sleeps for real, tests pass a
    /// sleeper that returns at once.
    init(
        baseURL: URL, deviceToken: String, session: URLSession, diagnostics: DiagnosticsLog,
        eventBackoffSleep: @escaping @Sendable (Duration) async throws -> Void
    ) {
        self.baseURL = baseURL
        self.deviceToken = deviceToken
        self.connectionGeneration = SHA256.hash(
            data: Data("\(baseURL.absoluteString)\0\(deviceToken)".utf8)
        ).map { String(format: "%02x", $0) }.joined()
        self.session = session
        self.diagnostics = diagnostics
        self.eventBackoffSleep = eventBackoffSleep
    }

    /// The pairing's name for the files the chat keeps on this device: the
    /// pending-message journal's folder and the chat cache's scope. A hash
    /// of the paired endpoint, so another Mac or a new pairing gets another
    /// name. The token stays out of the scope on purpose: maxd rotates it,
    /// and a rotated token must not orphan the messages still waiting in the
    /// journal. The token itself is never stored. Nonisolated: it reads only
    /// constants, so the cache writes can take the name off the main actor.
    nonisolated func pendingChatScope() -> String {
        pairingScope(baseURL: baseURL)
    }

    /// The scope older builds kept the journal under: it also hashed the
    /// device token, so a rotated token orphaned the journal. Read only to
    /// move that journal into `pendingChatScope()`.
    func legacyPendingChatScope() -> String {
        let payload = Data("max-chat-outbox-v1\0\(baseURL.absoluteString)\0\(deviceToken)".utf8)
        return SHA256.hash(data: payload).map { String(format: "%02x", $0) }.joined()
    }

    /// The live socket's address and the token it authenticates with,
    /// for the presence reporter (task 884): it keeps its own socket,
    /// because the live view's exists only while the owner watches.
    func liveSocketAddress() -> (baseURL: URL, token: String)? {
        liveWebSocketBaseURL(from: baseURL).map { ($0, deviceToken) }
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

    /// Asks macOS for one grant (tasks 440, 870). The prompt belongs to
    /// MaxAgent, so the engine raises it; the answer is the grant report
    /// after the owner replies. `bundleID` names the Automation target.
    /// Guarded by the kind's feature: an older engine is never sent a
    /// kind it does not accept. The wait outlasts a person reading the
    /// prompt, so this call gets a longer timeout than a read.
    public func requestPermission(
        _ kind: PermissionRequestKind, bundleID: String? = nil, engine: VersionOut
    ) async throws -> Permissions {
        try engine.require(kind.requiredFeature)
        return try await perform(
            .post, path: "v1/permissions/request",
            body: PermissionRequestBody(kind: kind.rawValue, bundleID: bundleID),
            timeout: 100
        )
    }

    // MARK: - Settings

    /// The engine settings the Mac's Claude section edits. The route exists on
    /// the Mac listener only, so the phone never calls it.
    public func claudeSettings() async throws -> EngineSettings {
        let out: EngineSettingsOut = try await perform(.get, path: "v1/settings")
        return out.settings
    }

    /// Saves the Claude model and effort; the engine restarts to apply them.
    /// maxd answers 422 for a model or effort its schema refuses.
    public func saveClaudeSettings(_ settings: EngineSettings) async throws {
        try await performVoid(
            .put,
            path: "v1/settings/claude",
            body: EngineSettingsBody(
                claudeModel: settings.claudeModel, claudeEffort: settings.claudeEffort.rawValue
            )
        )
    }

    public func createConversation(title: String?) async throws -> ConversationOut {
        try await perform(
            .post, path: "v1/conversations", body: CreateConversationRequest(title: title)
        )
    }

    /// The conversations, pinned first, then newest activity.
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

    /// Sends the pin field only to an engine that advertises it.
    func setPinned(id: String, pinned: Bool, engine: VersionOut) async throws -> ConversationOut {
        try engine.require(.conversationPinning)
        return try await perform(.patch, path: "v1/conversations/\(id)", body: ["pinned": pinned])
    }

    /// Deletes one conversation and everything that belongs to it. maxd
    /// answers 204 with no body, 404 for an unknown id, and 409 while the
    /// chat has a queued or running run.
    public func deleteConversation(id: String) async throws {
        try await performVoid(.delete, path: "v1/conversations/\(id)")
    }

    /// One conversation as the list shows it, with its approval mode, even
    /// before it has a message. maxd answers 404 for an unknown id.
    public func conversation(id: String) async throws -> ConversationOut {
        try await perform(.get, path: "v1/conversations/\(id)")
    }

    /// One conversation's change token, for the watch's live-update poll.
    /// maxd answers 404 when the chat no longer exists.
    public func conversationChange(id: String) async throws -> ConversationChangeOut {
        try await perform(.get, path: "v1/conversations/\(id)/change")
    }

    public func messages(conversationID: String) async throws -> [MessageOut] {
        try await perform(.get, path: "v1/conversations/\(conversationID)/messages")
    }

    public func sendMessage(
        conversationID: String, text: String, replyTo: ReplyToIn? = nil,
        source: MessageSource? = nil
    ) async throws -> CreatedRun {
        try await perform(
            .post, path: "v1/conversations/\(conversationID)/messages",
            body: CreateMessageRequest(text: text, replyTo: replyTo, source: source)
        )
    }

    func sendQueuedMessage(
        conversationID: String, text: String, messageID: UUID, replyTo: ReplyToIn? = nil,
        source: MessageSource? = nil
    ) async throws -> CreatedRun {
        try await perform(
            .put, path: "v1/conversations/\(conversationID)/messages/\(messageID.uuidString)",
            body: CreateMessageRequest(text: text, replyTo: replyTo, source: source)
        )
    }

    /// Edits one of the owner's messages: maxd cuts the chat at it, replaces
    /// its text and answers the new text. Answers 201 with the run, 404 for an
    /// unknown chat or message, 422 for a message that is not the owner's, and
    /// 409 while the chat has a reply in flight.
    public func editMessage(
        conversationID: String, messageID: UUID, text: String
    ) async throws -> CreatedRun {
        try await perform(
            .post,
            path: "v1/conversations/\(conversationID)/messages/\(engineMessageID(messageID))/edit",
            body: CreateMessageRequest(text: text)
        )
    }

    /// Asks for another answer to one turn, named by the owner's message or by
    /// its reply. maxd cuts the reply and everything after it, then answers the
    /// same turn again. Same answers as `editMessage`, without the 422 for a
    /// reply.
    public func regenerateMessage(
        conversationID: String, messageID: UUID
    ) async throws -> CreatedRun {
        try await perform(
            .post,
            path: "v1/conversations/\(conversationID)/messages/\(engineMessageID(messageID))/regenerate"
        )
    }

    /// Sets how risky actions run in one conversation and returns it as maxd
    /// stored it. A loosening to Full Auto carries the device `proof`;
    /// tightening passes nil and sends no proof field. maxd answers 404
    /// for an unknown id and 403 `needs_device_proof` for a loosening
    /// without a valid proof.
    public func setApprovalMode(
        conversationID: String, mode: ApprovalMode, proof: DeviceProof?
    ) async throws -> ConversationOut {
        try await perform(
            .patch,
            path: "v1/conversations/\(conversationID)",
            body: ApprovalModeRequest(approvalMode: mode, proof: proof)
        )
    }

    // MARK: - Approvals

    /// The approvals in one status, newest first. maxd takes a limit of 1 to 100.
    public func listApprovals(status: ApprovalStatus, limit: Int) async throws -> [Approval] {
        try await listApprovals(statuses: [status], limit: limit)
    }

    /// The approvals in these statuses, newest first across them all, in one
    /// request instead of one per status. The limit covers the combined list.
    public func listApprovals(statuses: [ApprovalStatus], limit: Int) async throws -> [Approval] {
        try await perform(
            .get,
            path: "v1/approvals",
            query: statuses.map { URLQueryItem(name: "status", value: $0.rawValue) }
                + [URLQueryItem(name: "limit", value: String(limit))]
        )
    }

    /// Allows or denies one pending approval. Plain approvals are
    /// bearer-only (task 717): no proof is sent and no biometric prompt
    /// runs; `proof` stays for a site-rule allow (task 246). maxd answers
    /// 409 when the approval is no longer pending or its run has ended.
    /// `timeout` bounds the POST (`approvalDecisionTimeout(origin:)`); nil
    /// keeps the URL loading default every other write keeps.
    /// `alwaysAllowSite` stores the per-site Web rule the card offered
    /// (task 246): it is encoded only when true and `engine` lists the
    /// `always_allow_site` feature, and the key is absent otherwise.
    public func decideApproval(
        id: String, allow: Bool, scope: ApprovalScope? = nil, proof: DeviceProof?,
        alwaysAllowSite: Bool = false, engine: VersionOut? = nil,
        timeout: TimeInterval? = nil
    ) async throws -> Approval {
        let guarded = alwaysAllowSite && engine?.supports(.alwaysAllowSite) == true
        return try await perform(
            .post,
            path: "v1/approvals/\(id)/decision",
            body: ApprovalDecisionRequest(
                allow: allow, scope: scope, proof: proof,
                alwaysAllowSite: guarded ? true : nil
            ),
            headers: [:], timeout: timeout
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
        try await performVoid(.delete, path: "v1/goals/\(id)")
    }

    public func listSchedules() async throws -> [Schedule] {
        try await perform(.get, path: "v1/schedules")
    }

    /// Creates a schedule. One born in Full Auto carries the device
    /// `proof` beside the spec (task 215); maxd answers 403
    /// `needs_device_proof` for a Full Auto create without a valid one.
    /// Sending the same `intent` again answers the schedule the first
    /// send made (task 761); maxd answers 409 for it with another spec.
    /// Send one only to an engine that lists `schedule_create_id`.
    public func createSchedule(
        _ spec: ScheduleSpec, proof: DeviceProof?, intent: UUID?
    ) async throws -> Schedule {
        try await perform(
            .post, path: "v1/schedules",
            body: ScheduleCreateRequest(spec: spec, proof: proof, intent: intent)
        )
    }

    public func updateSchedule(id: String, _ patch: SchedulePatch) async throws -> Schedule {
        try await updateSchedule(id: id, patch, proof: nil)
    }

    /// Updates a schedule, carrying the device `proof` a Full Auto
    /// content edit or loosening needs (task 278); maxd answers 403
    /// `needs_device_proof` without a valid one. Nil sends no field.
    public func updateSchedule(
        id: String, _ patch: SchedulePatch, proof: DeviceProof?
    ) async throws -> Schedule {
        try await perform(
            .patch, path: "v1/schedules/\(id)",
            body: SchedulePatchRequest(patch: patch, proof: proof)
        )
    }

    /// Deletes a schedule. maxd answers 204 with no body.
    public func deleteSchedule(id: String) async throws {
        try await performVoid(.delete, path: "v1/schedules/\(id)")
    }

    // MARK: - Activity

    /// The newest activity rows, newest first, including runs still in
    /// flight: the app asks for them with `include_running`, because an
    /// engine that never got the question sends only finished and waiting
    /// rows, and an app that cannot decode the state would lose the whole
    /// feed on one. The engine caps `limit` at 200.
    public func listActivity(limit: Int) async throws -> [ActivityItem] {
        try await perform(
            .get,
            path: "v1/activity",
            query: [
                URLQueryItem(name: "limit", value: String(limit)),
                URLQueryItem(name: "include_running", value: "true"),
            ]
        )
    }

    /// One run's recorded steps, grouped by agent (task 539). The route
    /// is listed in `guarded-routes.json`: throws `EngineCapabilityMissing`
    /// without a request when `engine` does not list `activity_run_steps`.
    public func listRunSteps(runID: String, engine: VersionOut) async throws -> RunSteps {
        try engine.require(.activityRunSteps)
        return try await perform(.get, path: "v1/runs/\(runID)/steps")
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

    /// Dismisses one idea. maxd answers 204 with no body, and 404 for an
    /// unknown id.
    public func dismissIdea(id: String) async throws {
        try await performVoid(.post, path: "v1/ideas/\(id)/dismiss")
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
        try await performVoid(.post, path: "v1/runs/\(id)/stop")
    }

    /// Stops every run in flight and returns the ids that stopped. An empty
    /// list means nothing was running, which is not an error.
    public func stopAllRuns() async throws -> [String] {
        let stopped: StoppedRunsOut = try await perform(.post, path: "v1/runs/stop", query: [])
        return stopped.stopped
    }
}
