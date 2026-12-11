import Foundation
import MaxKit

/// A version mismatch: the side that must update, and the sentence that says so.
struct MacUpdate: Equatable, Sendable {
    let side: UpdateSide
    let message: String
}

/// The local maxd the Mac app talks to, or why it cannot.
enum MacConnection {
    case ready(ChatSession, LiveViewModel, DesktopLiveViewModel, GoalsSession, MaxClient)
    /// maxd did not answer, but the chat can still open on its cached history.
    case offline(ChatSession, String)
    /// The engine's API version does not match this app's.
    case needsUpdate(MacUpdate)
    case unavailable(String)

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

    /// Reads the device token, then checks the engine's API version before the chat opens.
    /// A connection failure still opens the chat, on its cached history.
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
            return .unavailable(ownerFacingErrorText(for: error))
        }
    }

    /// Checks the engine's API version. A connection failure opens the chat on
    /// its cached history; any other failure leaves the app unavailable.
    @MainActor
    private static func connect(client: MaxClient, token: String, liveBaseURL: URL) async -> MacConnection {
        let server: VersionOut
        do {
            server = try await client.serverInfo()
        } catch {
            if isConnectionError(error) {
                return .offline(chatSession(client: client), ownerFacingErrorText(for: error))
            }
            return .unavailable(ownerFacingErrorText(for: error))
        }
        switch updateSide(compatibility(server: server, client: .current)) {
        case .mac:
            return .needsUpdate(
                MacUpdate(
                    side: .mac,
                    message: String(
                        localized: "The engine speaks API version \(server.apiVersion); this app speaks \(ClientVersion.current.apiVersion)."
                    )
                )
            )
        case .app:
            return .needsUpdate(
                MacUpdate(
                    side: .app,
                    message: String(
                        localized: "This app speaks API version \(ClientVersion.current.apiVersion); the engine speaks \(server.apiVersion)."
                    )
                )
            )
        case nil:
            // Enroll this Mac's device-proof key once, in the
            // background: silent when a key already exists, when this
            // Mac has no Touch ID, and when the engine is too old to
            // have the route, in which case the next launch retries.
            Task {
                _ = await enrollMacProofKey(
                    client: client, keyStore: DeviceProofKeyStore()
                )
            }
            let live = LiveViewModel(
                client: LiveClient(session: .shared),
                baseURL: liveBaseURL,
                token: token,
                maxWidth: 1280,
                maxHeight: 800
            )
            // Its own connection, started only when the inspector's
            // Desktop segment is shown: showing another Space's desktop
            // is useful even though the Mac does not re-render the browser.
            let desktop = DesktopLiveViewModel(
                client: LiveClient(session: .shared),
                baseURL: liveBaseURL,
                token: token,
                maxWidth: 1280,
                maxHeight: 800
            )
            return .ready(
                chatSession(client: client),
                live,
                desktop,
                GoalsSession(client: client),
                client
            )
        }
    }

    /// The app's chat: replies spoken through the system voice, history cached
    /// in the user's Caches folder.
    @MainActor
    private static func chatSession(client: MaxClient) -> ChatSession {
        ChatSession(client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory())
    }

    var session: ChatSession? {
        switch self {
        case .ready(let session, _, _, _, _), .offline(let session, _):
            return session
        case .needsUpdate, .unavailable:
            return nil
        }
    }

    var goals: GoalsSession? {
        if case .ready(_, _, _, let goals, _) = self { return goals }
        return nil
    }
}
