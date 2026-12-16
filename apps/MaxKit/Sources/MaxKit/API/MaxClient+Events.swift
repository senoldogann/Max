import Foundation

/// Decodes one SSE frame into the event the chat stream yields, or nil
/// when the frame's type is unknown and the frame is skipped. A known type
/// with a broken body still throws, as does a frame with no type at all.
func decodeRunEventFrame(_ frame: SSEFrame, decoder: JSONDecoder) throws -> RunEvent? {
    do {
        return try decoder.decode(RunEvent.self, from: Data(frame.data.utf8))
    } catch RunEventDecodingError.unknownType {
        return nil
    }
}

/// Whether one stream connection delivered a new stored event: its resume
/// cursor moved. The `started` frame carries no id and is replayed on every
/// fresh connection, so it never counts as progress.
func streamDeliveredEvents(cursorAtOpen: String?, cursorNow: String?) -> Bool {
    cursorNow != cursorAtOpen
}

/// The stream's failed connections in a row after one more ended: a
/// connection that delivered an event starts the count again at this one
/// drop, so a long run survives a flaky network that keeps making progress.
func streamFailuresInARow(previous: Int, deliveredEvents: Bool) -> Int {
    deliveredEvents ? 1 : previous + 1
}

extension MaxClient {
    // MARK: - Run events (SSE)

    /// Streams the events of a run, resuming from `Last-Event-ID` when the
    /// connection drops. Retries with backoff until `maxEventAttempts`
    /// connections in a row ended without a new event, then throws the
    /// last error. Finishes after a `done` or `error` event.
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

    private func streamEvents(
        runID: String, continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws {
        var lastEventID: String?
        var lastError: (any Error)?
        var failuresInARow = 0
        while true {
            if failuresInARow > 0 {
                await diagnostics.record(
                    .stream(at: .now, event: .reconnect, detail: "retry_\(failuresInARow + 1)")
                )
            }
            let cursorAtOpen = lastEventID
            do {
                let finished = try await openStream(
                    runID: runID, lastEventID: &lastEventID, continuation: continuation
                )
                if finished {
                    return
                }
                await diagnostics.record(
                    .stream(at: .now, event: .disconnect, detail: "stream_ended")
                )
            } catch let error as MaxClientError where !Self.isRetryable(error) {
                await recordStreamDisconnect(error)
                throw error
            } catch {
                lastError = error
                await recordStreamDisconnect(error)
            }
            failuresInARow = streamFailuresInARow(
                previous: failuresInARow,
                deliveredEvents: streamDeliveredEvents(cursorAtOpen: cursorAtOpen, cursorNow: lastEventID)
            )
            guard failuresInARow < Self.maxEventAttempts else { break }
            try await backoff(attempt: failuresInARow)
        }
        throw lastError ?? MaxClientError.streamEndedEarly(runID: runID, lastEventID: lastEventID)
    }

    /// Server errors and dropped connections are retried; a rejected request
    /// (4xx) or an event that does not decode would fail the same way again.
    private static func isRetryable(_ error: MaxClientError) -> Bool {
        switch error {
        case .http(let statusCode, _): return statusCode >= 500
        case .invalidResponse, .streamEndedEarly, .tailnetUnreachable: return true
        // A 426 cannot succeed on a retry: the app must update first.
        case .invalidURL, .decodingFailed, .policy, .updateNeeded, .deviceTokenRejected: return false
        }
    }

    /// Opens one SSE connection. Reports whether a terminal event ended the
    /// run and keeps the resume cursor even if reading the socket throws.
    private func openStream(
        runID: String,
        lastEventID: inout String?,
        continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws -> Bool {
        // Built by the same request builder as every REST call, so the
        // stream carries the device token and the API version header a
        // protected route requires; only the Accept differs.
        var request = try authorizedRequest(
            method: .get,
            path: "v1/runs/\(runID)/events",
            query: [URLQueryItem(name: "include_started", value: "true")]
        )
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        if let lastEventID {
            request.setValue(lastEventID, forHTTPHeaderField: "Last-Event-ID")
        }
        let (bytes, response) = try await session.bytes(
            for: request, delegate: DeviceEndpointRedirectGuard()
        )
        guard let http = response as? HTTPURLResponse, http.url == request.url else {
            throw MaxClientError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            var body = Data()
            for try await byte in bytes {
                body.append(byte)
            }
            throw MaxClientError.httpError(
                response: http, body: String(decoding: body, as: UTF8.self), requestedURL: request.url
            )
        }
        await diagnostics.record(
            .stream(at: .now, event: .connect, detail: "run_events")
        )
        // Feed raw bytes line by line: `AsyncBytes.lines` drops the blank
        // lines that end SSE frames, so no frame would ever dispatch.
        var parser = SSEParser()
        var line = Data()
        for try await byte in bytes {
            line.append(byte)
            guard byte == 0x0A else { continue }
            let frames = parser.feed(line)
            line.removeAll(keepingCapacity: true)
            for frame in frames {
                let event = try await decodeEvent(frame)
                // The resume cursor advances past a skipped frame too, so a
                // reconnect never replays the unknown event type.
                lastEventID = frame.id ?? lastEventID
                guard let event else { continue }
                continuation.yield(event)
                if event.isTerminal {
                    await diagnostics.record(
                        .stream(at: .now, event: .disconnect, detail: "terminal_event")
                    )
                    continuation.finish()
                    return true
                }
            }
        }
        return false
    }

    /// A frame with an unknown event type decodes to nil and is skipped
    /// without a decode failure; anything else that does not decode
    /// still ends the stream as before.
    private func decodeEvent(_ frame: SSEFrame) async throws -> RunEvent? {
        do {
            return try decodeRunEventFrame(frame, decoder: decoder)
        } catch {
            let failure = MaxClientError(decoding: error)
            await diagnostics.record(
                .stream(at: .now, event: .decodeFailure, detail: "run_event_decode_failed")
            )
            await recordDecode(failure, typeName: "RunEvent")
            throw failure
        }
    }

    /// One `stream` disconnect event, with a fixed detail naming the
    /// failure kind and never the error's own words.
    private func recordStreamDisconnect(_ error: Error) async {
        await diagnostics.record(
            .stream(at: .now, event: .disconnect, detail: Self.streamFailureDetail(error))
        )
    }

    /// The fixed detail for a stream that failed: an HTTP status, a
    /// decode failure, a dropped connection or a cancellation.
    private static func streamFailureDetail(_ error: Error) -> String {
        if let clientError = error as? MaxClientError {
            switch clientError {
            case .http(let statusCode, _): return "http_\(statusCode)"
            case .decodingFailed: return "decode_failed"
            case .invalidResponse: return "invalid_response"
            case .invalidURL: return "invalid_url"
            case .streamEndedEarly: return "stream_ended_early"
            case .policy(let failure): return "policy_\(failure.code)"
            case .updateNeeded: return "http_426"
            case .deviceTokenRejected: return "http_401"
            case .tailnetUnreachable: return "tailnet_unreachable"
            }
        }
        if let urlError = error as? URLError {
            return urlError.code == .cancelled ? "cancelled" : "url_\(urlError.code.rawValue)"
        }
        return "transport_failed"
    }

    private func backoff(attempt: Int) async throws {
        let milliseconds = min(250 * (1 << attempt), 4000)
        try await eventBackoffSleep(.milliseconds(milliseconds))
    }
}
