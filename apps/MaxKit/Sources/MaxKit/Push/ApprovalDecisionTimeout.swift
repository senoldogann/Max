import Foundation

/// The time iOS gives an app woken by a notification action that does not
/// open it, such as Deny: about 30 seconds from the tap until the app is
/// suspended, whether or not the completion handler has been called.
public let notificationActionBackgroundBudget: TimeInterval = 30

/// Where an approval decision is sent from, as its timeout reads it.
public enum ApprovalDecisionOrigin: Equatable, Sendable {
    /// From a screen in the running app, or a queued answer the
    /// foreground connection flushes: the app is not suspended under it.
    case inApp
    /// From a notification action, in the background time iOS gives it.
    case notificationAction
}

/// How long one approval decision POST may wait for maxd, or nil for the
/// URL loading default (60 seconds), as every other write keeps (task 532).
///
/// A decision sent from a notification action runs inside
/// `notificationActionBackgroundBudget`. Under the default, a silent
/// network suspends the app before the request fails, so the failure
/// notice is never posted and a Deny looks sent when it was not. 20
/// seconds fails the request with 10 left for posting the notice and
/// calling the completion handler, and for a budget iOS calls "about"
/// 30 seconds, not a promise.
///
/// The value is `URLRequest.timeoutInterval`: an idle interval, so on a
/// network that sends nothing (the case here) it is the whole wait. Deny
/// sends one POST and no proof, so this one bound covers the decision.
public func approvalDecisionTimeout(origin: ApprovalDecisionOrigin) -> TimeInterval? {
    switch origin {
    case .inApp:
        return nil
    case .notificationAction:
        return 20
    }
}
