import Foundation

/// The one HTTP transport path for every REST call `MaxClient` makes.
///
/// Each endpoint builds its request with `authorizedRequest` (through
/// `perform` or `performVoid`) and the request leaves through `send`, so
/// status handling and decoding errors are the same for every call. The
/// SSE event stream (`openStream` in MaxClient+Events.swift) and
/// `LiveClient` are separate paths and do not go through here.
///
/// `send` is also where the diagnostics trail is written: one `http`
/// event per call (a successful version poll folds as a `poll` event),
/// with a fresh `X-Max-Request-Id` the engine logs beside its own line.
/// The trail keeps the route template, status and timing, never a body,
/// a query or the token.
extension MaxClient {

    enum Method: String {
        case get = "GET"
        case post = "POST"
        case patch = "PATCH"
        case put = "PUT"
        case delete = "DELETE"
    }

    func perform<T: Decodable>(
        _ method: Method, path: String, headers: [String: String] = [:]
    ) async throws -> T {
        try await perform(method, path: path, query: [], headers: headers)
    }

    func perform<T: Decodable>(
        _ method: Method, path: String, query: [URLQueryItem],
        headers: [String: String] = [:]
    ) async throws -> T {
        var request = try authorizedRequest(method: method, path: path, query: query)
        for (name, value) in headers {
            request.setValue(value, forHTTPHeaderField: name)
        }
        if method == .get {
            request.timeoutInterval = Self.readTimeout
        }
        return try await decode(try await send(request, path: path))
    }

    func perform<T: Decodable, B: Encodable>(
        _ method: Method, path: String, body: B
    ) async throws -> T {
        try await perform(method, path: path, body: body, headers: [:])
    }

    /// A body-carrying call with extra request headers, such as the
    /// `If-Match` revision a policy change must match. A `timeout` replaces
    /// the URL loading default for this one request, as a decision sent
    /// from a notification action needs (`approvalDecisionTimeout`).
    func perform<T: Decodable, B: Encodable>(
        _ method: Method, path: String, body: B, headers: [String: String],
        timeout: TimeInterval? = nil
    ) async throws -> T {
        var request = try jsonRequest(method: method, path: path, body: body, headers: headers)
        if let timeout {
            request.timeoutInterval = timeout
        }
        return try await decode(try await send(request, path: path))
    }

    /// A body-carrying call that waits on the owner, such as a system
    /// permission prompt, with its own timeout in seconds.
    func perform<T: Decodable, B: Encodable>(
        _ method: Method, path: String, body: B, timeout: TimeInterval
    ) async throws -> T {
        var request = try jsonRequest(method: method, path: path, body: body, headers: [:])
        request.timeoutInterval = timeout
        return try await decode(try await send(request, path: path))
    }

    /// A call whose answer is bytes, not JSON: an attachment's file.
    /// The status is checked exactly as for a decoding call, and the
    /// read timeout applies, as for every other GET.
    func performData(_ method: Method, path: String) async throws -> Data {
        var request = try authorizedRequest(method: method, path: path, query: [])
        if method == .get {
            request.timeoutInterval = Self.readTimeout
        }
        return try await send(request, path: path)
    }

    /// A call whose answer has no body to decode, such as a 204 delete.
    /// The status is checked exactly as for a decoding call.
    func performVoid(
        _ method: Method, path: String, query: [URLQueryItem] = []
    ) async throws {
        let request = try authorizedRequest(method: method, path: path, query: query)
        _ = try await send(request, path: path)
    }

    /// A call whose answer is a file rather than JSON, such as the export
    /// archive. The status is checked like any other call, and the bytes
    /// are handed back as they arrived.
    func download(path: String) async throws -> Data {
        var request = try authorizedRequest(method: .get, path: path, query: [])
        request.setValue("application/zip", forHTTPHeaderField: "Accept")
        request.timeoutInterval = Self.downloadTimeout
        return try await send(request, path: path)
    }

    /// A body-carrying call whose answer has no body to decode.
    func performVoid<B: Encodable>(
        _ method: Method, path: String, body: B
    ) async throws {
        let request = try jsonRequest(method: method, path: path, body: body)
        _ = try await send(request, path: path)
    }

    /// A GET whose answer is bytes, not JSON: a card's picture. The
    /// status is checked exactly as for a decoding call; what the
    /// bytes are is the caller's to judge.
    func performData(_ method: Method, path: String, accept: String) async throws -> Data {
        var request = try authorizedRequest(method: method, path: path, query: [])
        request.timeoutInterval = Self.readTimeout
        request.setValue(accept, forHTTPHeaderField: "Accept")
        return try await send(request, path: path)
    }

    private func jsonRequest<B: Encodable>(
        method: Method, path: String, body: B
    ) throws -> URLRequest {
        try jsonRequest(method: method, path: path, body: body, headers: [:])
    }

    private func jsonRequest<B: Encodable>(
        method: Method, path: String, body: B, headers: [String: String]
    ) throws -> URLRequest {
        var request = try authorizedRequest(method: method, path: path, query: [])
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        for (name, value) in headers {
            request.setValue(value, forHTTPHeaderField: name)
        }
        request.httpBody = try JSONEncoder().encode(body)
        return request
    }

    /// Sends one request and checks the status. Every REST call leaves
    /// through here, and here is where its diagnostics event is written:
    /// a successful version poll as a `poll` event the ring folds, every
    /// other call as an `http` event. A cancelled call records nothing:
    /// the owner navigated away, the engine did nothing worth a trail.
    func send(_ request: URLRequest, path: String) async throws -> Data {
        var request = request
        let requestID = UUID()
        request.setValue(
            requestID.uuidString.lowercased(), forHTTPHeaderField: "X-Max-Request-Id"
        )
        let route = reportRouteTemplate(path: path)
        let method = request.httpMethod ?? "GET"
        let started = ContinuousClock.now
        do {
            let (data, response) = try await session.data(
                for: request, delegate: DeviceEndpointRedirectGuard()
            )
            let milliseconds = Self.milliseconds(since: started)
            guard let http = response as? HTTPURLResponse else {
                await recordHTTP(
                    method: method, route: route, status: 0, milliseconds: milliseconds,
                    errorCode: "invalid_response", requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            if isReportPoll(method: method, route: route), (200..<300).contains(http.statusCode) {
                await diagnostics.record(
                    .poll(at: .now, route: route, status: http.statusCode, count: 1)
                )
            } else {
                await recordHTTP(
                    method: method, route: route, status: http.statusCode,
                    milliseconds: milliseconds, errorCode: nil, requestID: requestID
                )
            }
            // All REST requests carry this device's bearer. A response
            // from a different URL proves nothing about the intended device.
            guard http.url == request.url else { throw MaxClientError.invalidResponse }
            try check(response: response, body: data, requestedURL: request.url)
            return data
        } catch let error as URLError where error.code == .cancelled {
            throw error
        } catch let error as MaxClientError {
            throw error
        } catch {
            await recordHTTP(
                method: method, route: route, status: 0,
                milliseconds: Self.milliseconds(since: started),
                errorCode: Self.errorCode(for: error), requestID: requestID
            )
            // A name that does not resolve is how an iPhone without
            // Tailscale meets the Mac's MagicDNS address. The trail keeps
            // the URLError code; the caller gets the typed failure so every
            // screen can say what to turn on.
            if let urlError = error as? URLError,
                let failure = tailnetUnreachableFailure(
                    code: urlError.code, host: request.url?.host
                )
            {
                throw failure
            }
            throw error
        }
    }

    /// One `http` event in the trail.
    private func recordHTTP(
        method: String, route: String, status: Int, milliseconds: Double,
        errorCode: String?, requestID: UUID
    ) async {
        await diagnostics.record(
            .http(
                at: .now, method: method, route: route, status: status,
                milliseconds: milliseconds, errorCode: errorCode, requestID: requestID
            )
        )
    }

    /// The fixed error code for a call that never got an HTTP answer: the
    /// `URLError` code number, never its message, which can carry a URL.
    private static func errorCode(for error: Error) -> String {
        if let urlError = error as? URLError {
            return "url_\(urlError.code.rawValue)"
        }
        return "transport_failed"
    }

    /// How long a call took, in milliseconds.
    private static func milliseconds(since started: ContinuousClock.Instant) -> Double {
        let elapsed = ContinuousClock.now - started
        return Double(elapsed.components.seconds) * 1000
            + Double(elapsed.components.attoseconds) / 1e15
    }

    /// Decodes one answer body. A body that does not decode throws
    /// `MaxClientError.decodingFailed` with the coding path of the
    /// field that failed, and leaves a `decode` event in the trail.
    func decode<T: Decodable>(_ data: Data) async throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            let failure = MaxClientError(decoding: error)
            await recordDecode(failure, typeName: String(describing: T.self))
            throw failure
        }
    }

    /// One `decode` event: the type that failed and the coding path of
    /// the field, never the body that did not decode.
    func recordDecode(_ failure: MaxClientError, typeName: String) async {
        guard case .decodingFailed(_, let codingPath, let failedType) = failure else {
            return
        }
        await diagnostics.record(
            .decode(
                at: .now, type: failedType.isEmpty ? typeName : failedType,
                codingPath: codingPath
            )
        )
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
        // Every protected route carries the API version this build speaks;
        // version discovery stays header-free, so the gate can always read
        // the engine's version and name the side to update.
        if path != "v1/version" {
            request.setValue(
                ClientVersion.current.apiHeaderValue,
                forHTTPHeaderField: ClientVersion.apiHeaderField
            )
            // This build gates Allow behind reading a full-text approval
            // row whole (task 361), so the engine may send one verbatim;
            // a build without the declaration keeps the excerpt row.
            request.setValue("approval-full-text", forHTTPHeaderField: "X-Max-Capabilities")
        }
        return request
    }

    func check(response: URLResponse, body: Data, requestedURL: URL?) throws {
        guard let http = response as? HTTPURLResponse else {
            throw MaxClientError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            let text = String(decoding: body, as: UTF8.self)
            throw MaxClientError.httpError(response: http, body: text, requestedURL: requestedURL)
        }
    }
}

/// With a redirect, the response cannot attest to the requested device
/// endpoint. Do not send the redirected request in the first place.
final class DeviceEndpointRedirectGuard: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}
