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
    static let engineURL = URL(string: "http://127.0.0.1:8770")

    /// A client with the token maxd last wrote, without the version check or
    /// the chat: for background pollers that only need a few API calls and
    /// reconnect often.
    static func localClient() throws -> MaxClient {
        guard let engineURL else { preconditionFailure("the engine URL literal is invalid") }
        let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
        return MaxClient(baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared)
    }

    /// Reads the device token and starts the chat, whose first round is also
    /// this connect's one version check: the version, the chat list and the
    /// cached chat's messages load together. A connection failure still
    /// opens the chat, on its cached history.
    @MainActor
    static func connect() async -> MacConnection {
        guard let engineURL else { preconditionFailure("the engine URL literal is invalid") }
        guard let liveBaseURL = liveWebSocketBaseURL(from: engineURL) else {
            preconditionFailure("the engine URL literal is invalid")
        }
        do {
            let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
            let client = MaxClient(baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared)
            return await connect(client: client, token: token, liveBaseURL: liveBaseURL)
        } catch {
            return .unavailable(localEngineProblem(for: error))
        }
    }

    /// A client whose engine speaks this app's API version, for a settings
    /// section that needs only a few calls: no chat, no live view. Nil when
    /// the token cannot be read, maxd does not answer, or the versions differ.
    @MainActor
    static func compatibleClient() async -> MaxClient? {
        do {
            let client = try localClient()
            let server = try await client.serverInfo()
            if let side = updateSide(compatibility(server: server, client: .current)) {
                connectionLogger.warning(
                    "No settings client: update needed on \(String(describing: side), privacy: .public)"
                )
                return nil
            }
            return client
        } catch {
            connectionLogger.warning(
                "No settings client: \(ownerFacingErrorText(for: error), privacy: .public)"
            )
            return nil
        }
    }

    /// Starts the chat and routes on its version check. A connection failure
    /// keeps the chat on its cached history; any other failure, or another
    /// API version, leaves the app unavailable and stops the chat.
    @MainActor
    private static func connect(client: MaxClient, token: String, liveBaseURL: URL) async -> MacConnection {
        let session = chatSession(client: client)
        let server: VersionOut
        switch await session.start() {
        case .success(let info):
            server = info
        case .failure(let error):
            if isConnectionError(error) {
                return .offline(session)
            }
            session.stopWatching()
            return .unavailable(localEngineProblem(for: error))
        }
        if let side = updateSide(compatibility(server: server, client: .current)) {
            session.stopWatching()
            return .needsUpdate(side)
        }
        // Enroll this Mac's device-proof key once, in the
        // background: silent when a key already exists, when this
        // Mac has no Touch ID, and when the engine is too old to
        // have the route, in which case the next launch retries.
        Task {
            _ = await enrollMacProofKey(client: client, keyStore: DeviceProofKeyStore())
        }
        let live = LiveViewModel(
            client: LiveClient(session: .shared), baseURL: liveBaseURL, token: token,
            maxWidth: 1280, maxHeight: 800
        )
        // Its own connection, started only when the inspector's
        // Desktop segment is shown: showing another Space's desktop
        // is useful even though the Mac does not re-render the browser.
        let desktop = DesktopLiveViewModel(
            client: LiveClient(session: .shared), baseURL: liveBaseURL, token: token,
            maxWidth: 1280, maxHeight: 800
        )
        return .ready(session, live, desktop, GoalsSession(client: client), client)
    }

    /// The app's chat: replies spoken through the system voice, history cached
    /// in the user's Caches folder.
    @MainActor
    private static func chatSession(client: MaxClient) -> ChatSession {
        ChatSession(client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory())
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
