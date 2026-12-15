import Foundation
import Observation

/// An owner-initiated download, with no automatic prepare, file write or share.
@MainActor
@Observable
public final class DiagnosticsExportSession {
    public enum Failure: Equatable, Sendable {
        case needsEngine
        case updateRequired
        case reportUnavailable
        case alreadyPreparing
        case tooLarge
        case unavailable
    }

    public enum State: Equatable, Sendable {
        case idle
        case preparing
        case ready(Data)
        case failed(Failure)
    }

    public private(set) var state: State = .idle

    @ObservationIgnored private let load: @Sendable (UUID?) async throws -> Data
    @ObservationIgnored private var current: UUID?
    @ObservationIgnored private var task: Task<Void, Never>?

    public convenience init(client: MaxClient) {
        self.init { reportID in
            let engine = try await client.serverInfo()
            return try await client.exportDiagnostics(reportID: reportID, engine: engine)
        }
    }

    init(load: @escaping @Sendable (UUID?) async throws -> Data) {
        self.load = load
    }

    /// The view calls this only from its prepare control. Repeated taps do
    /// not queue more work, and a previous result is not retained on retry.
    public func prepare(reportID: UUID?) async {
        guard task == nil, !Task.isCancelled else { return }
        let attempt = UUID()
        current = attempt
        state = .preparing
        let work = Task { [weak self, load] in
            do {
                let archive = try await load(reportID)
                self?.finish(Task.isCancelled ? .idle : .ready(archive), attempt: attempt)
            } catch is CancellationError {
                self?.finish(.idle, attempt: attempt)
            } catch let error as URLError where error.code == .cancelled {
                self?.finish(.idle, attempt: attempt)
            } catch {
                let next: State = Task.isCancelled ? .idle : .failed(Self.failure(for: error))
                self?.finish(next, attempt: attempt)
            }
        }
        task = work
        await withTaskCancellationHandler {
            await work.value
        } onCancel: {
            work.cancel()
        }
    }

    /// A closed or replaced sheet gives up its pending request and bytes.
    public func clear() {
        current = nil
        task?.cancel()
        task = nil
        state = .idle
    }

    private func finish(_ state: State, attempt: UUID) {
        guard current == attempt else { return }
        current = nil
        task = nil
        self.state = state
    }

    /// Translate the wire's fixed status only; an error body may contain
    /// information not meant for the diagnostic sheet.
    static func failure(for error: Error) -> Failure {
        if error is EngineCapabilityMissing { return .updateRequired }
        if let failure = error as? MaxClientError {
            switch failure {
            case .tailnetUnreachable: return .needsEngine
            case .updateNeeded: return .updateRequired
            case .http(statusCode: 404, body: _): return .reportUnavailable
            case .http(statusCode: 409, body: _): return .alreadyPreparing
            case .http(statusCode: 413, body: _): return .tooLarge
            default: return .unavailable
            }
        }
        if let url = error as? URLError {
            switch url.code {
            case .notConnectedToInternet, .cannotFindHost, .cannotConnectToHost,
                .networkConnectionLost, .timedOut:
                return .needsEngine
            default: break
            }
        }
        return .unavailable
    }
}
