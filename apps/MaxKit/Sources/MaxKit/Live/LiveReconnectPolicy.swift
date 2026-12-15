import Foundation

/// When a dropped live-view socket is worth another attempt, and how long
/// to wait first. Pure, so the backoff and the retry decision are unit
/// tests, not hopes.
///
/// The live view reconnects with backoff: 1 second, doubling to 30, then
/// every 30 seconds until the view goes away. A refusal from the engine
/// never recovers by reconnecting, so those errors still end the stream.
public struct LiveReconnectPolicy: Sendable, Equatable {
    /// The wait before the first retry.
    public var initialDelay: Duration
    /// The longest wait between retries.
    public var maximumDelay: Duration
    /// Each wait is the previous one times this, up to the maximum.
    public var multiplier: Double

    public init(
        initialDelay: Duration = .seconds(1),
        maximumDelay: Duration = .seconds(30),
        multiplier: Double = 2
    ) {
        self.initialDelay = initialDelay
        self.maximumDelay = maximumDelay
        self.multiplier = multiplier
    }

    /// The wait before attempt `attempt` (1-based): the initial delay
    /// multiplied each time, capped at the maximum, so a dead Mac is
    /// re-polled every 30 seconds instead of every second.
    public func delay(forAttempt attempt: Int) -> Duration {
        let exponent = max(attempt - 1, 0)
        let seconds = Self.seconds(of: initialDelay) * pow(multiplier, Double(exponent))
        return .seconds(Int(min(seconds, Self.seconds(of: maximumDelay))))
    }

    /// A duration as seconds, whole and fractional: `Duration` exposes
    /// its two components, not a `TimeInterval`.
    private static func seconds(of duration: Duration) -> Double {
        let parts = duration.components
        return Double(parts.seconds) + Double(parts.attoseconds) / 1e18
    }

    /// Whether a failed stream is worth another attempt. A refusal from
    /// the engine (a bad token, an update needed, a coded refusal, a
    /// protocol error) never recovers by reconnecting; a dropped socket
    /// or a transport failure does. Cancellation is never retried: the
    /// view asked the stream to stop.
    public func shouldRetry(error: Error) -> Bool {
        if error is CancellationError {
            return false
        }
        if let liveError = error as? LiveClientError {
            switch liveError {
            case .closed:
                return true
            case .unauthorized, .serverError, .codedError, .invalidMessage:
                return false
            }
        }
        if let clientError = error as? MaxClientError,
            case .updateNeeded = clientError
        {
            return false
        }
        return true
    }
}
