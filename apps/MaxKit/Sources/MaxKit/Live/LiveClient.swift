import Foundation

/// Errors from the live-view WebSocket.
public enum LiveClientError: Error, Equatable {
    /// The server closed the connection with code 4401: the token was rejected.
    case unauthorized
    /// The server sent a `{"error": ...}` message.
    case serverError(String)
    /// The server sent a coded `{"code": ..., "error": ...}` message and
    /// closed with 4501, for example `screen_recording_required`.
    case codedError(code: String, message: String)
    /// The server closed the connection without a frame error.
    case closed(code: Int)
    /// A text message arrived that is not a JSON error object.
    case invalidMessage(String)
}

extension LiveClientError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unauthorized:
            return String(localized: "maxd rejected the device token", table: "Live", bundle: .module)
        case .serverError(let message), .codedError(_, let message):
            return String(localized: "maxd live view failed: \(message)", table: "Live", bundle: .module)
        case .closed(let code):
            return String(localized: "the live view connection closed with code \(code)", table: "Live", bundle: .module)
        case .invalidMessage(let message):
            return String(localized: "maxd sent an unexpected live view message: \(message)", table: "Live", bundle: .module)
        }
    }
}

/// The live view's base URL: the REST base URL with `ws` or `wss` as the scheme.
/// Returns nil when `httpURL` cannot be split into components.
public func liveWebSocketBaseURL(from httpURL: URL) -> URL? {
    guard var components = URLComponents(url: httpURL, resolvingAgainstBaseURL: false) else {
        return nil
    }
    let scheme = components.scheme == "https" ? "wss" : "ws"
    components.scheme = scheme
    return components.url
}

/// Who holds control of a run, as the engine answers a take-control or
/// hand-back message.
public enum LiveRunHolder: String, Sendable, Equatable, Decodable {
    case owner
    case agent
}

/// One event from the live-view WebSocket: a frame, the browser going
/// idle (no page, or only a blank page) and back, a dropped socket about
/// to be retried, or who holds a run after a take-control or hand-back.
/// The engine reports idle on the stream, so the view never has to guess
/// from a timer.
public enum LiveStreamEvent: Sendable, Equatable {
    case frame(LiveFrame)
    case browserIdle(Bool)
    /// The socket dropped and the client is retrying: `attempt` counts
    /// the retry (1-based). The view shows a reconnecting state instead
    /// of the stale frame until a frame or an idle report arrives.
    case reconnecting(attempt: Int)
    /// The stream finished: `error` is the failure text, or nil on a
    /// normal close. The client never yields this; the view model
    /// applies it when the stream ends, so a finished stream is never
    /// shown as reconnecting.
    case ended(error: String?)
    case control(holder: LiveRunHolder, runID: String)
    /// The engine refused one input batch (the run is not held by this
    /// connection, or its page cannot take input right now). The stream
    /// stays open; only that batch went nowhere.
    case inputRefused
}

/// The live-view socket, behind a seam the tests drive with a scripted
/// stream: the production client is the real WebSocket actor. A default
/// argument is not allowed on a protocol requirement, so every caller
/// through this protocol passes its `reconnectPolicy`.
public protocol LiveStreamClient: Sendable {
    func connect(
        baseURL: URL,
        token: String,
        stream: LiveStreamKind,
        maxWidth: Int,
        maxHeight: Int,
        reconnectPolicy: LiveReconnectPolicy
    ) -> AsyncThrowingStream<LiveStreamEvent, Error>
    func stop() async throws
    func requestKeyFrame() async throws
    func acknowledgeDesktopFrame(sequence: UInt64) async throws
}

extension LiveClient: LiveStreamClient {}

private struct TokenMessage: Encodable {
    var token: String
}

private struct ErrorMessage: Decodable {
    var code: String?
    var error: String
}

/// The engine's `{"browser_idle": true}` state message, sent when the
/// browser has no page to show and when it has one again.
private struct BrowserIdleMessage: Decodable {
    var browserIdle: Bool

    private enum CodingKeys: String, CodingKey {
        case browserIdle = "browser_idle"
    }
}

/// The engine's `{"control": holder, "run_id": ...}` answer to a
/// take-control or hand-back message.
private struct ControlMessage: Decodable {
    var control: LiveRunHolder
    var runID: String

    private enum CodingKeys: String, CodingKey {
        case control
        case runID = "run_id"
    }
}

/// An actor over `URLSessionWebSocketTask` for the maxd live-view WebSocket
/// (`GET /v1/live`, see `engine/src/maxd/api/live.py`).
///
/// Browsers cannot set headers on a WebSocket, so the device token travels
/// as the first message instead of in a header or the query string.
///
/// A dropped socket reconnects with backoff (`LiveReconnectPolicy`): the
/// stream yields `.reconnecting` and tries again, so the view shows a
/// reconnecting state instead of a frozen frame. A refusal from the
/// engine (a bad token, an update needed, a coded refusal) still ends
/// the stream, and stopping cancels the loop.
public actor LiveClient {
    private let session: URLSession
    private var task: URLSessionWebSocketTask?
    /// Whether the current connection delivered any event. A drop after
    /// a working connection starts the backoff again from the first
    /// delay instead of carrying the old attempt count.
    private var deliveredSinceConnect = false

    public init(session: URLSession) {
        self.session = session
    }

    /// Connects, sends the token and the watch message, then streams live
    /// events until the connection closes or `stop()` is called. The server
    /// closes with code 4401 on a bad token, which surfaces as
    /// `LiveClientError.unauthorized`.
    ///
    /// A dropped socket is retried with `reconnectPolicy` backoff: the
    /// stream yields `.reconnecting` and tries again instead of failing,
    /// until the engine refuses, the server closes normally, or the
    /// stream is cancelled. Stopping cancels the loop, including a
    /// backoff wait.
    public nonisolated func connect(
        baseURL: URL,
        token: String,
        stream: LiveStreamKind,
        maxWidth: Int,
        maxHeight: Int,
        reconnectPolicy: LiveReconnectPolicy = LiveReconnectPolicy()
    ) -> AsyncThrowingStream<LiveStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                await self.stream(
                    baseURL: baseURL,
                    token: token,
                    stream: stream,
                    maxWidth: maxWidth,
                    maxHeight: maxHeight,
                    policy: reconnectPolicy,
                    continuation: continuation
                )
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// Sends `{"stop": true}` and closes the connection. A no-op when not connected.
    /// The socket is closed even when sending the stop message fails; that error is rethrown.
    public func stop() async throws {
        guard let task else { return }
        self.task = nil
        defer { task.cancel(with: .normalClosure, reason: nil) }
        try await send(.stop, on: task)
    }

    /// Asks the engine for a fresh desktop key frame after a gap or a
    /// decode error. A no-op when not connected.
    public func requestKeyFrame() async throws {
        guard let task else { return }
        try await send(.requestKeyFrame, on: task)
    }

    /// Takes control of one run for the owner, optionally to finish the
    /// current step themselves in the live view. A no-op when
    /// not connected. The engine answers who holds the run now as a
    /// `.control` stream event. Send only when the engine lists
    /// `live_remote_input`.
    public func takeControl(runID: String, finishStep: Bool) async throws {
        guard let task else { return }
        try await send(.takeControl(runID: runID, finishStep: finishStep), on: task)
    }

    /// Hands one run back to the agent, which continues from the page
    /// as the owner left it. A no-op when not connected.
    public func handBack(runID: String) async throws {
        guard let task else { return }
        try await send(.handBack(runID: runID), on: task)
    }

    /// Sends the owner's pointer, wheel and key events for a held run's
    /// page, split into batches the engine accepts. Nothing typed is
    /// kept by the engine. A no-op when not connected or `events` is
    /// empty.
    public func sendInput(runID: String, events: [LiveInputEvent]) async throws {
        guard let task else { return }
        for batch in liveInputBatches(events) {
            try await send(.input(runID: runID, events: batch), on: task)
        }
    }

    /// Acknowledges desktop frames up to `sequence` (cumulative), which is
    /// what lets the host send more. A no-op when not connected.
    public func acknowledgeDesktopFrame(sequence: UInt64) async throws {
        guard let task else { return }
        try await send(.desktopAck(sequence: sequence), on: task)
    }

    // MARK: - Private

    /// One stream, retried while the socket keeps dropping. A normal
    /// close ends the stream; a refusal ends it with the error; a
    /// dropped socket yields `.reconnecting` and tries again after the
    /// policy's backoff. Cancellation (the view stopped) ends it
    /// quietly, including a backoff wait.
    private func stream(
        baseURL: URL,
        token: String,
        stream: LiveStreamKind,
        maxWidth: Int,
        maxHeight: Int,
        policy: LiveReconnectPolicy,
        continuation: AsyncThrowingStream<LiveStreamEvent, Error>.Continuation
    ) async {
        var attempt = 0
        while true {
            deliveredSinceConnect = false
            do {
                try await run(
                    baseURL: baseURL,
                    token: token,
                    stream: stream,
                    maxWidth: maxWidth,
                    maxHeight: maxHeight,
                    continuation: continuation
                )
                continuation.finish()
                return
            } catch is CancellationError {
                continuation.finish()
                return
            } catch {
                if Task.isCancelled {
                    continuation.finish()
                    return
                }
                guard policy.shouldRetry(error: error) else {
                    continuation.finish(throwing: error)
                    return
                }
                attempt = deliveredSinceConnect ? 1 : attempt + 1
                continuation.yield(.reconnecting(attempt: attempt))
                do {
                    try await Task.sleep(for: policy.delay(forAttempt: attempt))
                } catch {
                    continuation.finish()
                    return
                }
            }
        }
    }

    /// One connection: sends the token and the watch message, then
    /// streams live events. Returns when the server closes normally;
    /// throws when the socket drops or the engine refuses.
    private func run(
        baseURL: URL,
        token: String,
        stream: LiveStreamKind,
        maxWidth: Int,
        maxHeight: Int,
        continuation: AsyncThrowingStream<LiveStreamEvent, Error>.Continuation
    ) async throws {
        let url = baseURL.appendingPathComponent("v1/live")
        // The upgrade is a protected device route like the REST calls, so
        // it carries the API version header; the token still travels as
        // the first message, as browsers cannot set headers.
        var request = URLRequest(url: url)
        request.setValue(
            ClientVersion.current.apiHeaderValue,
            forHTTPHeaderField: ClientVersion.apiHeaderField
        )
        let socket = session.webSocketTask(with: request)
        // The socket's first message carries the device token. Do not
        // transmit it on a WebSocket reached through a redirect.
        socket.delegate = DeviceEndpointRedirectGuard()
        task = socket
        socket.resume()
        defer {
            // However the stream ends (stop, cancellation, server close),
            // the socket closes with it: on the engine that disconnect is
            // what ends capture when the last viewer leaves, so a dropped
            // stream must never leave a viewer behind.
            socket.cancel(with: .normalClosure, reason: nil)
            if task === socket { task = nil }
        }
        do {
            try await send(TokenMessage(token: token), on: socket)
            let watch: LiveControlMessage = stream == .desktop
                ? .watchDesktop(maxWidth: maxWidth, maxHeight: maxHeight)
                : .watchBrowser(maxWidth: maxWidth, maxHeight: maxHeight)
            try await send(watch, on: socket)
        } catch {
            if Self.refusedForUpdate(socket) {
                // No refusal body was received on this path, so the
                // side to update cannot be known; the empty body
                // falls back to naming this app.
                throw MaxClientError.updateNeeded(body: "")
            }
            if socket.closeCode.rawValue == 4401 {
                throw LiveClientError.unauthorized
            }
            throw error
        }
        while true {
            let message: URLSessionWebSocketTask.Message
            do {
                message = try await socket.receive()
            } catch {
                if Task.isCancelled { throw error }
                if Self.refusedForUpdate(socket) {
                    // As above: a close code carries no body, so the
                    // side cannot be known and names this app.
                    throw MaxClientError.updateNeeded(body: "")
                }
                switch socket.closeCode {
                case .invalid: throw error
                case .normalClosure:
                    // The server closed normally: the stream ends, it is
                    // not a dropped socket, so there is nothing to retry.
                    return
                case let code where code.rawValue == 4401: throw LiveClientError.unauthorized
                case let code: throw LiveClientError.closed(code: code.rawValue)
                }
            }
            switch message {
            case .data(let data):
                continuation.yield(.frame(try decodeLiveFrame(data)))
                deliveredSinceConnect = true
            case .string(let text):
                if let idle = Self.browserIdleState(from: text) {
                    continuation.yield(.browserIdle(idle))
                    deliveredSinceConnect = true
                } else if let control = Self.controlState(from: text) {
                    continuation.yield(control)
                } else if Self.isInputRefusal(text) {
                    continuation.yield(.inputRefused)
                } else if Self.isPresenceRefusal(text) {
                    // Dropped: an old engine refusing a presence report
                    // changes no visible state (task 884).
                } else {
                    try handleTextMessage(text)
                }
            @unknown default:
                break
            }
        }
    }

    /// Whether the engine refused this build's API version: an HTTP 426 on
    /// the upgrade, or a close with code 4426. The engine cannot answer
    /// 426 on the live-view WebSocket, so on a version mismatch it sends
    /// an `api_version_mismatch` message and closes with 4426 before
    /// reading the token; whichever of the two the client sees first is
    /// the same update-needed state the version gate shows, not a
    /// live-view failure, so the stream throws
    /// `MaxClientError.updateNeeded` and the owner reads the update
    /// sentence instead of a socket error.
    private static func refusedForUpdate(_ socket: URLSessionWebSocketTask) -> Bool {
        (socket.response as? HTTPURLResponse)?.statusCode == 426
            || isVersionMismatchClose(code: socket.closeCode.rawValue)
    }

    /// Whether a close code is the engine's API-version refusal (4426),
    /// the WebSocket counterpart of an HTTP 426.
    static func isVersionMismatchClose(code: Int) -> Bool {
        code == 4426
    }

    /// The idle state in a `{"browser_idle": ...}` message, or nil when
    /// the text is not one. Checked before the error path: an idle message
    /// carries no `error` key, so it is not an error.
    private static func browserIdleState(from text: String) -> Bool? {
        guard let data = text.data(using: .utf8),
            let message = try? JSONDecoder().decode(BrowserIdleMessage.self, from: data)
        else { return nil }
        return message.browserIdle
    }

    /// The control state in a `{"control": ..., "run_id": ...}` answer,
    /// or nil when the text is not one. Checked before the error path:
    /// a control answer carries no `error` key, so it is not an error.
    private static func controlState(from text: String) -> LiveStreamEvent? {
        guard let data = text.data(using: .utf8),
            let message = try? JSONDecoder().decode(ControlMessage.self, from: data)
        else { return nil }
        return .control(holder: message.control, runID: message.runID)
    }

    /// Whether a text message is the engine refusing one input batch.
    /// That refusal is not a stream failure: the engine keeps the
    /// connection open and echoes no input, so the view words it and
    /// the picture stays live.
    static func isInputRefusal(_ text: String) -> Bool {
        guard let data = text.data(using: .utf8),
            let message = try? JSONDecoder().decode(ErrorMessage.self, from: data),
            message.code == nil
        else { return false }
        return message.error == "the run is not held by this connection"
            || message.error == "the held page cannot take input right now"
    }

    /// Whether a text message is an old engine refusing a presence
    /// report it does not know (task 884). Presence is best-effort: the
    /// old engine answers this uncoded error and keeps the socket open,
    /// presence never registers, and today's alerts keep sending, so
    /// the reply is dropped and no visible state changes.
    static func isPresenceRefusal(_ text: String) -> Bool {
        guard let data = text.data(using: .utf8),
            let message = try? JSONDecoder().decode(ErrorMessage.self, from: data),
            message.code == nil
        else { return false }
        return message.error
            == "expected watch browser, watch desktop, request key frame, stop, control, or input"
    }

    private func handleTextMessage(_ text: String) throws {
        throw Self.error(forTextMessage: text)
    }

    /// The error one text message means. An `api_version_mismatch`
    /// message is the engine refusing this build's API version before
    /// the 4426 close, so it maps to the same update-needed state as
    /// an HTTP 426, never a coded live-view failure.
    static func error(forTextMessage text: String) -> Error {
        guard let data = text.data(using: .utf8),
            let error = try? JSONDecoder().decode(ErrorMessage.self, from: data)
        else {
            return LiveClientError.invalidMessage(text)
        }
        if error.code == "api_version_mismatch" {
            // The raw message is the body: it carries the engine's
            // `api_version` flat, which is what names the side to
            // update. The `error` sentence alone cannot.
            return MaxClientError.updateNeeded(body: text)
        }
        if let code = error.code {
            return LiveClientError.codedError(code: code, message: error.error)
        }
        return LiveClientError.serverError(error.error)
    }

    private func send(
        _ message: LiveControlMessage, on socket: URLSessionWebSocketTask
    ) async throws {
        try await socket.send(.string(try message.encoded()))
    }

    private func send<T: Encodable>(_ value: T, on socket: URLSessionWebSocketTask) async throws {
        let data = try JSONEncoder().encode(value)
        guard let text = String(data: data, encoding: .utf8) else {
            throw LiveClientError.invalidMessage("could not encode the live view message")
        }
        try await socket.send(.string(text))
    }
}
