import Foundation
import MaxKit
import OSLog

private let connectionLogger = Logger(subsystem: "dev.senoldogan.max", category: "connection")

/// The local maxd the Mac app talks to, or why it cannot.
enum MacConnection {
    /// The first connect has not answered yet: nothing failed, so nothing
    /// offers a retry.
    case starting
    case ready(ChatSession, LiveViewModel, DesktopLiveViewModel, GoalsSession, MaxClient)
    /// maxd did not answer, but the chat can still open on its cached history.
    case offline(ChatSession)
    /// The engine's API version does not match this app's; the side to update.
    case needsUpdate(UpdateSide)
    case unavailable(LocalEngineProblem)

    /// maxd listens on loopback only; the app reads the device token maxd writes for it.
    static var engineURL: URL { LocalEngine.baseURL(environment: ProcessInfo.processInfo.environment) }

    /// The screen tour's pinned connection screen, when it asked for one
    /// (`LocalEngine.tourConnectionFixture`, test mode only); nil connects
    /// for real. The needs-update side is `.mac`, the background-update
    /// wording the owner meets first.
    static var tourFixture: MacConnection? {
        switch LocalEngine.tourConnectionFixture(environment: ProcessInfo.processInfo.environment) {
        case .starting:
            return .starting
        case .notRunning:
            return .unavailable(.notAnswering)
        case .needsUpdate:
            return .needsUpdate(.mac)
        case nil:
            return nil
        }
    }

    /// A client with the token maxd last wrote, without the version check or
    /// the chat: for background pollers that only need a few API calls and
    /// reconnect often.
    static func localClient() throws -> MaxClient {
        let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
        return MaxClient(baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared)
    }

    /// Reads the device token and starts the chat, whose first round is also
    /// this connect's one version check: the version, the chat list and the
    /// cached chat's messages load together. A connection failure still
    /// opens the chat, on its cached history. `handover` is what the chat
    /// being replaced hands over, nil at launch; it prepares the new chat
    /// before its start.
    @MainActor
    static func connect(
        handover: ChatSessionHandover?, recoveringChat: ChatSession?
    ) async -> MacConnection {
        let engineURL = Self.engineURL
        guard let liveBaseURL = liveWebSocketBaseURL(from: engineURL) else {
            preconditionFailure("no live WebSocket URL for \(engineURL)")
        }
        do {
            let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
            let client = MaxClient(baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared)
            if let recoveringChat {
                switch await recoveringChat.retryOfflineChat(for: client, trigger: .engineBack) {
                case .keepOffline:
                    return .offline(recoveringChat)
                case .recovered(let version):
                    return ready(recoveringChat, client: client, token: token, liveBaseURL: liveBaseURL, server: version)
                case .startReplacement:
                    if Task.isCancelled { return .offline(recoveringChat) }
                }
            }
            return await connect(client: client, token: token, liveBaseURL: liveBaseURL, handover: handover)
        } catch {
            return .unavailable(localEngineProblem(for: error))
        }
    }

    /// Starts the chat and routes on its version check. A connection failure
    /// keeps the chat on its cached history; any other failure, or another
    /// API version, leaves the app unavailable and stops the chat.
    @MainActor
    private static func connect(
        client: MaxClient, token: String, liveBaseURL: URL, handover: ChatSessionHandover?
    ) async -> MacConnection {
        let session = chatSession(client: client)
        if let handover {
            session.prepare(replacing: handover)
        }
        // A start a newer selection superseded routes only its update
        // gate: its failure belongs to a check the owner already moved
        // past, and the newer selection owns the connection. A chat it
        // left lost still opens offline; anything else is ready, with no
        // version answer to read the live-input flag from until the
        // session's poll syncs it (task 356).
        let server: VersionOut?
        switch await session.start() {
        case .applied(.success(let info)), .superseded(.success(let info)):
            server = info
        case .applied(.failure(let error)):
            if isConnectionError(error) {
                return .offline(session)
            }
            session.stopWatching()
            return .unavailable(localEngineProblem(for: error))
        case .superseded(.failure(_)):
            if session.connectionState == .lost {
                return .offline(session)
            }
            server = nil
        }
        if let server, let side = updateSide(compatibility(server: server, client: .current)) {
            session.stopWatching()
            return .needsUpdate(side)
        }
        return ready(session, client: client, token: token, liveBaseURL: liveBaseURL, server: server)
    }

    @MainActor
    private static func ready(
        _ session: ChatSession, client: MaxClient, token: String, liveBaseURL: URL, server: VersionOut?
    ) -> MacConnection {
        // Reconfirm the current local row's key without blocking chat
        // startup. Foreground proof also checks the row before signing.
        Task {
            _ = await enrollMacProofKey(client: client, keyStore: DeviceProofKeyStore())
        }
        let live = LiveViewModel(
            client: LiveClient(session: .shared), baseURL: liveBaseURL, token: token,
            maxWidth: 1280, maxHeight: 800
        )
        live.remoteInputAvailable = server?.supports(.liveRemoteInput) ?? false
        // Its own connection, started only when the inspector's
        // Desktop segment is shown: showing another Space's desktop
        // is useful even though the Mac does not re-render the browser.
        let desktop = DesktopLiveViewModel(
            client: LiveClient(session: .shared), baseURL: liveBaseURL, token: token,
            maxWidth: 1280, maxHeight: 800
        )
        // A goal the owner marks done plays the avatar's `goal_achieved`
        // once, through the chat that owns the reactions.
        let goals = GoalsSession(client: client)
        goals.onGoalAchieved = { [weak session] in session?.addReaction(.goalAchieved) }
        return .ready(session, live, desktop, goals, client)
    }

    /// The app's chat: replies spoken through the system voice, history cached
    /// in the user's Caches folder.
    @MainActor
    private static func chatSession(client: MaxClient) -> ChatSession {
        ChatSession(
            client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory(),
            lastReached: nil
        )
    }

    /// The live client, or nil while there is no usable connection.
    var client: MaxClient? {
        if case .ready(_, _, _, _, let client) = self { return client }
        return nil
    }

    var session: ChatSession? {
        switch self {
        case .ready(let session, _, _, _, _), .offline(let session):
            return session
        case .starting, .needsUpdate, .unavailable:
            return nil
        }
    }

    var goals: GoalsSession? {
        if case .ready(_, _, _, let goals, _) = self { return goals }
        return nil
    }
}
