import Foundation
@testable import MaxKit

/// A maxd whose answers the test releases one at a time, in the order it
/// chooses, so a load that finishes late is reproduced without sleeps.
/// Every request is held until the test answers it.
final class HeldEngine: URLProtocol {
    nonisolated(unsafe) static var requests = HeldRequests()

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let key = "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")"
        Self.requests.arrive(HeldRequest(key: key, loader: self, runLoop: CFRunLoopGetCurrent()))
    }

    override func stopLoading() {}

    /// A client whose every request goes to this engine.
    static func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [HeldEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    /// One chat as maxd lists it.
    static func conversationJSON(_ id: String) -> String {
        """
        {"id":"\(id)","title":"\(id)","created_at":"2026-12-11T01:00:00Z",\
        "display_title":"\(id)","last_message_at":"2026-12-11T01:00:00Z",\
        "approval_mode":"full_auto","origin":"chat","title_kind":"literal"}
        """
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

    private struct Waiter {
        let id: UUID
        let key: String
        let continuation: CheckedContinuation<HeldRequest?, Never>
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
    private let loader: URLProtocol
    private let runLoop: CFRunLoop

    init(key: String, loader: URLProtocol, runLoop: CFRunLoop) {
        self.key = key
        self.loader = loader
        self.runLoop = runLoop
    }

    func answer(_ body: String) {
        let loader = self.loader
        deliver {
            let response = HTTPURLResponse(
                url: loader.request.url!, statusCode: 200, httpVersion: nil,
                headerFields: ["Content-Type": "application/json"]
            )!
            loader.client?.urlProtocol(loader, didReceive: response, cacheStoragePolicy: .notAllowed)
            loader.client?.urlProtocol(loader, didLoad: Data(body.utf8))
            loader.client?.urlProtocolDidFinishLoading(loader)
        }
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
