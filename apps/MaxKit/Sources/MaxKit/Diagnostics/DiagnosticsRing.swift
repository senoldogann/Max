import Foundation

/// The routes the apps call on a timer: the chat's two-second version
/// watch, and the Mac's approval and pairing notifiers.
private let reportPolledRoutes: Set<String> = [
    "v1/version", "v1/approvals", "v1/pairing/pending", "v1/browser-teach",
]

/// Whether a call is one of the timer polls, as a pure function. A
/// successful poll is recorded as a `poll` event, never as `http`.
public func isReportPoll(method: String, route: String) -> Bool {
    method == "GET" && reportPolledRoutes.contains(route)
}

/// The ring after one more event, as a pure function: the last `limit`
/// events, oldest first.
///
/// Polls that say nothing new never push the rest of the trail out of the
/// ring. The trailing poll block is the run of poll events and failed
/// polls at the end of the ring. A successful poll folds into the block's
/// poll for the same route and status, raising its count and keeping the
/// first poll's time, so pollers that interleave still fold. A failed poll
/// the block already holds, with the same route, status and error code, is
/// dropped: the first failure stays, and the next event that is not a poll
/// (a connection transition, a screen) closes the block.
public func appending(_ event: ReportEvent, to ring: [ReportEvent], limit: Int) -> [ReportEvent] {
    let blockStart = trailingPollBlockStart(ring)
    var next = ring
    switch event {
    case .poll(_, let route, let status, let count) where (200..<300).contains(status):
        let match = next[blockStart...].lastIndex { candidate in
            guard case .poll(_, let candidateRoute, let candidateStatus, _) = candidate else {
                return false
            }
            return candidateRoute == route && candidateStatus == status
        }
        if let match, case .poll(let firstAt, _, _, let foldedCount) = next[match] {
            next[match] = .poll(at: firstAt, route: route, status: status, count: foldedCount + count)
        } else {
            next.append(event)
        }
    case .http where failedPollKey(event) != nil:
        let key = failedPollKey(event)
        if !next[blockStart...].contains(where: { failedPollKey($0) == key }) {
            next.append(event)
        }
    default:
        next.append(event)
    }
    return Array(next.suffix(max(0, limit)))
}

/// What makes two failed polls the same failure.
private struct FailedPollKey: Equatable {
    let route: String
    let status: Int
    let errorCode: String?
}

/// The failure an `http` event records for a timer poll, or nil for any
/// other event, including a poll that succeeded.
private func failedPollKey(_ event: ReportEvent) -> FailedPollKey? {
    guard case .http(_, let method, let route, let status, _, let errorCode, _) = event,
        isReportPoll(method: method, route: route),
        !(200..<300).contains(status)
    else {
        return nil
    }
    return FailedPollKey(route: route, status: status, errorCode: errorCode)
}

/// The index where the trailing run of polls and failed polls starts;
/// the ring's end index when the last event is something else.
private func trailingPollBlockStart(_ ring: [ReportEvent]) -> Int {
    var start = ring.endIndex
    while start > ring.startIndex {
        let previous = ring[start - 1]
        if case .poll = previous {
            start -= 1
        } else if failedPollKey(previous) != nil {
            start -= 1
        } else {
            break
        }
    }
    return start
}
