import Foundation
import os

/// Reports whether this app is in the foreground, so maxd does not
/// push what the owner is already looking at (task 884).
///
/// The report rides the live socket (`LivePresenceMessage`), but on
/// its own connection: the live view's socket exists only while the
/// owner watches a stream, and presence must hold whenever the app
/// is in front. The engine expires a foreground report after 90
/// seconds, so it repeats every 30 while the app stays in the
/// foreground; leaving sends one background report and closes the
/// socket, so pushes resume at once instead of at the expiry.
///
/// Best-effort throughout: a failed report is dropped and the next
/// repeat retries, because the worst case is today's behaviour, a
/// push the owner did not need. An old engine refuses the presence
/// message and keeps the socket open; the reply is drained and
/// ignored, as `LiveClient` drops it. A refused token (4401) or
/// API version (4426) stops reporting until the client or the
/// foreground state changes, instead of reconnecting into the same
/// refusal every repeat.
public actor PresenceReporter {
    /// How often the foreground report repeats: well inside the
    /// engine's 90-second expiry, so one lost repeat changes nothing.
    static let repeatInterval = Duration.seconds(30)
    /// Reports closer together than this are one: the Mac poller
    /// hands over its state every few seconds.
    private static let minimumInterval: TimeInterval = 20

    private let session: URLSession
    private var client: MaxClient?
    private var address: (baseURL: URL, token: String)?
    private var foreground = false
    private var socket: URLSessionWebSocketTask?
    private var isConnecting = false
    private var refused = false
    private var lastReportAt: Date?
    private var heartbeat: Task<Void, Never>?
    /// Bumped by every `update`, so a slower earlier call never
    /// overwrites a newer one's client after its await.
    private var updateGeneration = 0
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "Presence")

    public init(session: URLSession = .shared) {
        self.session = session
    }

    /// The app's current client (nil with no usable connection) and
    /// whether it is in the foreground. Call on every change of
    /// either; repeats of the same state are cheap.
    public func update(client: MaxClient?, foreground: Bool) async {
        updateGeneration += 1
        let generation = updateGeneration
        if client !== self.client {
            let newAddress = await client?.liveSocketAddress()
            guard generation == updateGeneration else { return }
            self.client = client
            address = newAddress
            refused = false
            closeSocket()
        }
        let wasForeground = self.foreground
        self.foreground = foreground
        if foreground {
            if !wasForeground { refused = false }
            await reportForeground(force: !wasForeground)
            startHeartbeat()
        } else {
            heartbeat?.cancel()
            heartbeat = nil
            if wasForeground, let socket, !isConnecting,
                let text = try? LiveControlMessage.presence(foreground: false).encoded()
            {
                // One background report before the socket closes, so
                // pushes resume now; a failure only waits out the
                // engine's expiry, so it is dropped.
                try? await socket.send(.string(text))
            }
            closeSocket()
        }
    }

    /// Sends the foreground report, connecting first when needed.
    /// `force` skips the minimum interval (a foreground change and
    /// the heartbeat's repeat); a report already connecting covers
    /// this one, because it sends presence after its token.
    private func reportForeground(force: Bool) async {
        guard foreground, !refused, let address, !isConnecting else { return }
        if socket != nil, !force, let lastReportAt,
            Date().timeIntervalSince(lastReportAt) < Self.minimumInterval
        {
            return
        }
        if socket == nil {
            guard await connect(address) else { return }
        }
        guard foreground, let socket else { return }
        do {
            try await socket.send(
                .string(try LiveControlMessage.presence(foreground: true).encoded())
            )
            lastReportAt = Date()
        } catch {
            logger.warning(
                "presence report failed: \(error.localizedDescription, privacy: .public)"
            )
            if self.socket === socket { closeSocket() }
        }
    }

    /// Opens the socket and authenticates it with the device token
    /// as its first message, as the live view does. True when the
    /// socket is ready for the presence report; a refusal or a
    /// failure leaves no socket and the next repeat retries, unless
    /// the engine refused the token or the API version.
    private func connect(_ address: (baseURL: URL, token: String)) async -> Bool {
        var request = URLRequest(url: address.baseURL.appendingPathComponent("v1/live"))
        request.setValue(
            ClientVersion.current.apiHeaderValue,
            forHTTPHeaderField: ClientVersion.apiHeaderField
        )
        let socket = session.webSocketTask(with: request)
        // The first message carries the device token; never send it
        // on a socket reached through a redirect.
        socket.delegate = DeviceEndpointRedirectGuard()
        self.socket = socket
        isConnecting = true
        defer { isConnecting = false }
        socket.resume()
        drain(socket)
        do {
            let token = try JSONSerialization.data(
                withJSONObject: ["token": address.token], options: [.sortedKeys]
            )
            guard let text = String(data: token, encoding: .utf8) else {
                if self.socket === socket { closeSocket() }
                return false
            }
            try await socket.send(.string(text))
        } catch {
            if self.socket === socket {
                noteRefusal(socket)
                closeSocket()
            }
            return false
        }
        return self.socket === socket
    }

    /// Reads whatever the engine sends back, so a refusal is seen
    /// and the socket never fills: an old engine's answer to a
    /// presence report is ignored, and a close ends the socket so
    /// the next repeat reconnects.
    private func drain(_ socket: URLSessionWebSocketTask) {
        Task { [weak self] in
            while true {
                do {
                    _ = try await socket.receive()
                } catch {
                    await self?.socketEnded(socket)
                    return
                }
            }
        }
    }

    private func socketEnded(_ socket: URLSessionWebSocketTask) {
        guard self.socket === socket else { return }
        noteRefusal(socket)
        closeSocket()
    }

    /// A token or version refusal will not heal by reconnecting:
    /// stop until `update` brings a new client or foreground state.
    private func noteRefusal(_ socket: URLSessionWebSocketTask) {
        let code = socket.closeCode.rawValue
        if code == 4401 || LiveClient.isVersionMismatchClose(code: code) {
            refused = true
        }
    }

    private func closeSocket() {
        let socket = self.socket
        self.socket = nil
        lastReportAt = nil
        socket?.cancel(with: .normalClosure, reason: nil)
    }

    private func startHeartbeat() {
        guard heartbeat == nil else { return }
        heartbeat = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: Self.repeatInterval)
                if Task.isCancelled { return }
                await self?.reportForeground(force: true)
            }
        }
    }
}
