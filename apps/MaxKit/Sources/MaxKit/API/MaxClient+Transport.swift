import Foundation

/// The one HTTP transport path for every REST call `MaxClient` makes.
///
/// Each endpoint builds its request with `authorizedRequest` (through
/// `perform` or `performVoid`) and the request leaves through `send`, so
/// status handling and decoding errors are the same for every call. The
/// SSE event stream (`openStream` in MaxClient+Events.swift) and
/// `LiveClient` are separate paths and do not go through here.
extension MaxClient {

    enum Method: String {
        case get = "GET"
        case post = "POST"
        case patch = "PATCH"
        case put = "PUT"
        case delete = "DELETE"
    }

    func perform<T: Decodable>(_ method: Method, path: String) async throws -> T {
        try await perform(method, path: path, query: [])
    }

    func perform<T: Decodable>(
        _ method: Method, path: String, query: [URLQueryItem]
    ) async throws -> T {
        let request = try authorizedRequest(method: method, path: path, query: query)
        return try decode(try await send(request))
    }

    func perform<T: Decodable, B: Encodable>(
        _ method: Method, path: String, body: B
    ) async throws -> T {
        let request = try jsonRequest(method: method, path: path, body: body)
        return try decode(try await send(request))
    }

    /// A call whose answer has no body to decode, such as a 204 delete.
    /// The status is checked exactly as for a decoding call.
    func performVoid(_ method: Method, path: String) async throws {
        let request = try authorizedRequest(method: method, path: path, query: [])
        _ = try await send(request)
    }

    /// A body-carrying call whose answer has no body to decode.
    func performVoid<B: Encodable>(
        _ method: Method, path: String, body: B
    ) async throws {
        let request = try jsonRequest(method: method, path: path, body: body)
        _ = try await send(request)
    }

    private func jsonRequest<B: Encodable>(
        method: Method, path: String, body: B
    ) throws -> URLRequest {
        var request = try authorizedRequest(method: method, path: path, query: [])
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        return request
    }

    /// Sends one request and checks the status. Every REST call leaves
    /// through here.
    func send(_ request: URLRequest) async throws -> Data {
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
        return data
    }

    /// Decodes one answer body. A body that does not decode throws
    /// `MaxClientError.decodingFailed` with the coding path of the
    /// field that failed.
    func decode<T: Decodable>(_ data: Data) throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw MaxClientError(decoding: error)
        }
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
        return request
    }

    func check(response: URLResponse, body: Data) throws {
        guard let http = response as? HTTPURLResponse else {
            throw MaxClientError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            let text = String(decoding: body, as: UTF8.self)
            throw MaxClientError.http(statusCode: http.statusCode, body: text)
        }
    }
}
