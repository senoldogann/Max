import Foundation

/// Errors from the live-view WebSocket.
public enum LiveClientError: Error, Equatable {
    /// The server closed the connection with code 4401: the token was rejected.
    case unauthorized
    /// The server sent a `{"error": ...}` message.
    case serverError(String)
    /// The server closed the connection without a frame error.
    case closed(code: Int)
    /// A text message arrived that is not a JSON error object.
    case invalidMessage(String)
}

extension LiveClientError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unauthorized:
            return "maxd rejected the device token"
        case .serverError(let message):
            return "maxd live view failed: \(message)"
        case .closed(let code):
            return "the live view connection closed with code \(code)"
        case .invalidMessage(let message):
            return "maxd sent an unexpected live view message: \(message)"
        }
    }
}

private struct TokenMessage: Encodable {
    var token: String
}

private struct WatchMessage: Encodable {
    var watch = "browser"
    var maxWidth: Int
    var maxHeight: Int

    enum CodingKeys: String, CodingKey {
        case watch
        case maxWidth = "max_width"
        case maxHeight = "max_height"
    }
}

private struct StopMessage: Encodable {
    var stop = true
}

private struct ErrorMessage: Decodable {
    var error: String
}

/// An actor over `URLSessionWebSocketTask` for the maxd live-view WebSocket
/// (`GET /v1/live`, see `engine/src/maxd/api/live.py`).
///
/// Browsers cannot set headers on a WebSocket, so the device token travels
/// as the first message instead of in a header or the query string. There
/// is no reconnect loop yet: a dropped connection ends the stream.
public actor LiveClient {
    private let session: URLSession
    private var task: URLSessionWebSocketTask?

    public init(session: URLSession) {
        self.session = session
    }

    /// Connects, sends the token and the watch message, then streams live
    /// frames until the connection closes or `stop()` is called. The server
    /// closes with code 4401 on a bad token, which surfaces as
    /// `LiveClientError.unauthorized`.
    public nonisolated func connect(
        baseURL: URL,
        token: String,
        maxWidth: Int = 1280,
        maxHeight: Int = 800
    ) -> AsyncThrowingStream<LiveFrame, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    try await self.run(
                        baseURL: baseURL,
                        token: token,
                        maxWidth: maxWidth,
                        maxHeight: maxHeight,
                        continuation: continuation
                    )
                } catch is CancellationError {
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// Sends `{"stop": true}` and closes the connection. A no-op when not connected.
    public func stop() async {
        guard let task else { return }
        self.task = nil
        try? await send(StopMessage(), on: task)
        task.cancel(with: .normalClosure, reason: nil)
    }

    // MARK: - Private

    private func run(
        baseURL: URL,
        token: String,
        maxWidth: Int,
        maxHeight: Int,
        continuation: AsyncThrowingStream<LiveFrame, Error>.Continuation
    ) async throws {
        let url = baseURL.appendingPathComponent("v1/live")
        let socket = session.webSocketTask(with: url)
        task = socket
        socket.resume()
        defer { task = nil }
        do {
            try await send(TokenMessage(token: token), on: socket)
            try await send(
                WatchMessage(maxWidth: maxWidth, maxHeight: maxHeight),
                on: socket
            )
        } catch {
            if socket.closeCode?.rawValue == 4401 {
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
                switch socket.closeCode?.rawValue {
                case 4401: throw LiveClientError.unauthorized
                case 1000:
                    continuation.finish()
                    return
                case .some(let code): throw LiveClientError.closed(code: code)
                case .none: throw error
                }
            }
            switch message {
            case .data(let data):
                continuation.yield(try decodeLiveFrame(data))
            case .string(let text):
                try handleTextMessage(text)
            @unknown default:
                break
            }
        }
    }

    private func handleTextMessage(_ text: String) throws {
        guard let data = text.data(using: .utf8),
            let error = try? JSONDecoder().decode(ErrorMessage.self, from: data)
        else {
            throw LiveClientError.invalidMessage(text)
        }
        throw LiveClientError.serverError(error.error)
    }

    private func send<T: Encodable>(_ value: T, on socket: URLSessionWebSocketTask) async throws {
        let data = try JSONEncoder().encode(value)
        guard let text = String(data: data, encoding: .utf8) else {
            throw LiveClientError.invalidMessage("could not encode the live view message")
        }
        try await socket.send(.string(text))
    }
}
