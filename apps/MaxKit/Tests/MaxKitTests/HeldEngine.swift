import Foundation
import Synchronization
@testable import MaxKit

/// A maxd whose answers the test releases one at a time, in the order it
/// chooses, so a load that finishes late is reproduced without sleeps.
/// Every request is held until the test answers it.
///
/// Each client gets its own engine, told apart by a host name of its own, so
/// tests that run in parallel in one process never see each other's requests.
final class HeldEngine: URLProtocol {
    private static let engines = Mutex<[String: HeldRequests]>([:])

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let key = "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")"
        let host = request.url?.host() ?? ""
        let requests = Self.engines.withLock { $0[host] }
        guard let requests else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        requests.arrive(
            HeldRequest(
                key: key, loader: self, runLoop: CFRunLoopGetCurrent(), body: Self.body(of: request)
            )
        )
    }

    override func stopLoading() {
        let host = request.url?.host() ?? ""
        Self.engines.withLock { $0[host] }?.stopped(self)
    }

    /// A client whose every request goes to a new engine of its own, and the
    /// requests that engine holds.
    static func makeEngine() -> (client: MaxClient, requests: HeldRequests, host: String) {
        let host = "held-\(UUID().uuidString.lowercased()).test"
        let requests = HeldRequests()
        engines.withLock { $0[host] = requests }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [HeldEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200),
            // The reconnect count is still what the tests check; only the pause is skipped.
            eventBackoffSleep: { _ in }
        )
        return (client, requests, host)
    }

    /// The body a request carried: URLSession hands it over as data or as a
    /// stream, depending on how the client built the request.
    static func body(of request: URLRequest) -> Data {
        if let body = request.httpBody { return body }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(buffer, count: count)
        }
        return data
    }

    /// Forgets the engine of a client that is no longer used.
    static func release(host: String) {
        engines.withLock { $0[host] = nil }
    }

    /// One chat as maxd lists it.
    static func conversationJSON(_ id: String) -> String {
        """
        {"id":"\(id)","title":"\(id)","created_at":"2026-12-11T01:00:00Z",\
        "display_title":"\(id)","last_message_at":"2026-12-11T01:00:00Z",\
        "approval_mode":"full_auto","origin":"chat","title_kind":"literal"}
        """
    }

    /// The chat's owner message with a reply still running: the run the
    /// chat follows by streaming its events.
    static func runningMessagesJSON(
        conversationID: String, text: String, hexID: String, runID: String
    ) -> String {
        stateMessagesJSON(
            conversationID: conversationID, text: text, hexID: hexID, runID: runID,
            runState: "running"
        )
    }

    /// The chat's owner message whose run carries the state the test names,
    /// including a state this build does not know.
    static func stateMessagesJSON(
        conversationID: String, text: String, hexID: String, runID: String, runState: String
    ) -> String {
        """
        [{"id":"\(hexID)","conversation_id":"\(conversationID)","role":"user",\
        "text":"\(text)","created_at":"2026-12-11T01:00:00Z",\
        "run_id":"\(runID)","run_state":"\(runState)"}]
        """
    }

    /// One server-sent event frame carrying a run event payload.
    static func eventFrame(id: Int, json: String) -> String {
        "id: \(id)\ndata: \(json)\n\n"
    }

    /// One owner message in a chat, with a fixed id the test can find.
    static func messagesJSON(conversationID: String, text: String, hexID: String) -> String {
        """
        [{"id":"\(hexID)","conversation_id":"\(conversationID)","role":"user",\
        "text":"\(text)","created_at":"2026-12-11T01:00:00Z"}]
        """
    }
}

/// The requests that arrived and the tests waiting for them.
final class HeldRequests: @unchecked Sendable {
    /// How long a test waits for a request before it fails instead of hanging.
    static let hangGuard: Duration = .seconds(30)

    private let lock = NSLock()
    private var arrived: [HeldRequest] = []
    private var waiting: [Waiter] = []
    private var stoppedLoaders: [ObjectIdentifier] = []

    private struct Waiter {
        let id: UUID
        let key: String
        let continuation: CheckedContinuation<HeldRequest?, Never>
    }

    /// Whether a request with this key arrived and nobody took it yet.
    func hasArrived(_ key: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return arrived.contains { $0.key == key }
    }

    /// URL loading cancelled this request's load, as it does for a stream
    /// the client stopped reading.
    func stopped(_ loader: URLProtocol) {
        lock.lock()
        stoppedLoaders.append(ObjectIdentifier(loader))
        lock.unlock()
    }

    func isStopped(_ request: HeldRequest) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return stoppedLoaders.contains(request.loaderID)
    }

    func arrive(_ request: HeldRequest) {
        lock.lock()
        if let index = waiting.firstIndex(where: { $0.key == request.key }) {
            let waiter = waiting.remove(at: index)
            lock.unlock()
            waiter.continuation.resume(returning: request)
            return
        }
        arrived.append(request)
        lock.unlock()
    }

    /// The next request with this key ("GET /v1/conversations/A/messages"),
    /// once it arrives; nil when it never does within the hang guard.
    func next(_ key: String) async -> HeldRequest? {
        let id = UUID()
        let guardTask = Task { [weak self] in
            try? await Task.sleep(for: Self.hangGuard)
            guard !Task.isCancelled else { return }
            self?.giveUp(id)
        }
        defer { guardTask.cancel() }
        return await withCheckedContinuation { continuation in
            lock.lock()
            if let index = arrived.firstIndex(where: { $0.key == key }) {
                let request = arrived.remove(at: index)
                lock.unlock()
                continuation.resume(returning: request)
                return
            }
            waiting.append(Waiter(id: id, key: key, continuation: continuation))
            lock.unlock()
        }
    }

    private func giveUp(_ id: UUID) {
        lock.lock()
        guard let index = waiting.firstIndex(where: { $0.id == id }) else {
            lock.unlock()
            return
        }
        let waiter = waiting.remove(at: index)
        lock.unlock()
        waiter.continuation.resume(returning: nil)
    }
}

/// One held request. Its answer is delivered on the loading thread's run
/// loop, where URL loading expects its protocol's callbacks.
final class HeldRequest: @unchecked Sendable {
    let key: String
    /// The body the request carried, so a test can check what the app sent.
    let body: Data
    private let loader: URLProtocol
    private let runLoop: CFRunLoop

    init(key: String, loader: URLProtocol, runLoop: CFRunLoop, body: Data) {
        self.key = key
        self.loader = loader
        self.runLoop = runLoop
        self.body = body
    }

    var loaderID: ObjectIdentifier { ObjectIdentifier(loader) }

    /// The timeout the request was sent with, as URL loading received it.
    var timeoutInterval: TimeInterval { loader.request.timeoutInterval }

    /// The cache policy the request was sent with (task 893).
    var cachePolicy: URLRequest.CachePolicy { loader.request.cachePolicy }

    /// The body as text, as the tests read the JSON the app sent.
    var bodyText: String { String(decoding: body, as: UTF8.self) }

    /// The query string the request carried, if any (task 871).
    var query: String? { loader.request.url?.query }

    func answer(_ body: String) {
        answer(status: 200, body: body)
    }

    /// Answers with raw bytes, for a picture answer (task 871).
    func answer(status: Int, data: Data, headers: [String: String] = [:]) {
        let loader = self.loader
        let fields = ["Content-Type": "application/octet-stream"]
            .merging(headers) { _, rhs in rhs }
        deliver {
            let response = HTTPURLResponse(
                url: loader.request.url!, statusCode: status, httpVersion: nil,
                headerFields: fields
            )!
            loader.client?.urlProtocol(loader, didReceive: response, cacheStoragePolicy: .notAllowed)
            loader.client?.urlProtocol(loader, didLoad: data)
            loader.client?.urlProtocolDidFinishLoading(loader)
        }
    }

    func answer(status: Int, body: String, headers: [String: String] = [:]) {
        let loader = self.loader
        let fields = ["Content-Type": "application/json"].merging(headers) { _, rhs in rhs }
        deliver {
            let response = HTTPURLResponse(
                url: loader.request.url!, statusCode: status, httpVersion: nil,
                headerFields: fields
            )!
            loader.client?.urlProtocol(loader, didReceive: response, cacheStoragePolicy: .notAllowed)
            loader.client?.urlProtocol(loader, didLoad: Data(body.utf8))
            loader.client?.urlProtocolDidFinishLoading(loader)
        }
    }

    /// Starts an event stream: the response head, with no body yet.
    func openStream() {
        let loader = self.loader
        deliver {
            let response = HTTPURLResponse(
                url: loader.request.url!, statusCode: 200, httpVersion: nil,
                headerFields: ["Content-Type": "text/event-stream"]
            )!
            loader.client?.urlProtocol(loader, didReceive: response, cacheStoragePolicy: .notAllowed)
        }
    }

    /// One chunk of an open event stream.
    func send(_ chunk: String) {
        let loader = self.loader
        deliver { loader.client?.urlProtocol(loader, didLoad: Data(chunk.utf8)) }
    }

    /// Ends an open event stream cleanly, as maxd does after a terminal
    /// event.
    func finish() {
        let loader = self.loader
        deliver { loader.client?.urlProtocolDidFinishLoading(loader) }
    }

    func fail(_ code: URLError.Code) {
        let loader = self.loader
        deliver {
            loader.client?.urlProtocol(loader, didFailWithError: URLError(code))
        }
    }

    private func deliver(_ body: @escaping () -> Void) {
        CFRunLoopPerformBlock(runLoop, CFRunLoopMode.commonModes.rawValue, body)
        CFRunLoopWakeUp(runLoop)
    }
}
