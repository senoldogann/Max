import Foundation

extension MaxClient {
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

    private func streamEvents(
        runID: String, continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws {
        var lastEventID: String?
        var lastError: (any Error)?
        for attempt in 1...Self.maxEventAttempts {
            do {
                let finished = try await openStream(
                    runID: runID, lastEventID: &lastEventID, continuation: continuation
                )
                if finished {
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

    /// Opens one SSE connection. Reports whether a terminal event ended the
    /// run and keeps the resume cursor even if reading the socket throws.
    private func openStream(
        runID: String,
        lastEventID: inout String?,
        continuation: AsyncThrowingStream<RunEvent, Error>.Continuation
    ) async throws -> Bool {
        let url = baseURL.appendingPathComponent("v1/runs/\(runID)/events")
            .appending(queryItems: [URLQueryItem(name: "include_started", value: "true")])
        var request = URLRequest(url: url)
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
        var line = Data()
        for try await byte in bytes {
            line.append(byte)
            guard byte == 0x0A else { continue }
            let frames = parser.feed(line)
            line.removeAll(keepingCapacity: true)
            for frame in frames {
                let event = try decodeEvent(frame)
                lastEventID = frame.id ?? lastEventID
                continuation.yield(event)
                if event.isTerminal {
                    continuation.finish()
                    return true
                }
            }
        }
        return false
    }

    private func decodeEvent(_ frame: SSEFrame) throws -> RunEvent {
        do {
            return try decoder.decode(RunEvent.self, from: Data(frame.data.utf8))
        } catch {
            throw MaxClientError(decoding: error)
        }
    }

    private func backoff(attempt: Int) async throws {
        let milliseconds = min(250 * (1 << attempt), 4000)
        try await Task.sleep(for: .milliseconds(milliseconds))
    }
}
