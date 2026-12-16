import Foundation
import Observation

/// What a grant read needs from maxd. `MaxClient` has these members, so the
/// app passes its local client and a test passes a fake.
public protocol OnboardingGrantsReading: Sendable {
    func permissions() async throws -> Permissions
}

/// The app's local client is the concrete grant reader. An actor is Sendable,
/// so its async `permissions()` satisfies the requirement.
extension MaxClient: OnboardingGrantsReading {}

/// The grant read behind the welcome window and Settings → Setup.
///
/// One read runs at a time and a refresh asked for during a read runs after
/// it, so a grant given meanwhile is not lost. Two rules come from the review
/// of task 420 (audit finding M90):
///
/// - A read cancelled because its caller went away is no new read: the last
///   grants stay and no error text is written. The base cleared both and left
///   the still-open Setup pane with a "Try again" row after the owner closed
///   the welcome window.
/// - A request waiting behind a cancelled read is not run inside the
///   cancelled task: the gate keeps it for the next caller (`RefreshGate`'s
///   `waiting` phase). Otherwise the second load ran in the cancelled task and
///   failed with the same cancellation.
@MainActor
@Observable
public final class OnboardingGrantsReader {
    /// The grants maxd last reported, or nil before the first read.
    public private(set) var permissions: Permissions?
    /// Why the last read failed, or nil. A cancelled read writes none.
    public private(set) var errorText: String?

    private var client: OnboardingGrantsReading?
    private var gate = RefreshGate()
    private let makeClient: @MainActor () throws -> OnboardingGrantsReading
    private let failureText: (Error) -> String

    /// - Parameters:
    ///   - makeClient: makes the client, once, and again after a failure: a
    ///     restarted maxd writes a new device token. Throwing means no token
    ///     is readable yet, which is a failure like any other.
    ///   - failureText: the owner-facing words for a read failure.
    public init(
        makeClient: @escaping @MainActor () throws -> OnboardingGrantsReading,
        failureText: @escaping (Error) -> String
    ) {
        self.makeClient = makeClient
        self.failureText = failureText
    }

    /// True while a read runs, or while a request waits for one.
    public var isLoading: Bool { gate.isLoading }

    /// Records a grant report from a permission request (task 440): it
    /// replaces the rows and clears the last failure.
    public func accept(_ report: Permissions) {
        permissions = report
        errorText = nil
    }

    /// Records why a permission request failed, keeping the last grants.
    public func recordFailure(_ error: Error) {
        errorText = failureText(error)
    }

    /// Reads the grants. A refresh asked for while a read runs is not
    /// dropped: the running caller reads again when it ends. A caller whose
    /// task is cancelled stops after its own read and leaves a waiting
    /// request to the next caller.
    public func refresh() async {
        guard gate.ask() else { return }
        while true {
            if await load() {
                gate.finishCancelled()
                return
            }
            guard gate.finish() else { return }
        }
    }

    /// Reads once. True when the read ended because the task was cancelled,
    /// so the caller hands the gate the cancellation and keeps the last read.
    @discardableResult
    public func load() async -> Bool {
        do {
            if client == nil { client = try makeClient() }
            guard let client else { return false }
            let report = try await client.permissions()
            permissions = report
            errorText = nil
            return false
        } catch is CancellationError {
            return true
        } catch let error as URLError where error.code == .cancelled {
            return true
        } catch {
            permissions = nil
            client = nil
            errorText = failureText(error)
            return false
        }
    }
}
