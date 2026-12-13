import Foundation

/// The local notification an answer tapped on an approval notification
/// earns when sending it fails, decided here as a pure function of the
/// error so the app adapter only posts what this returns (task 390,
/// found by the task 365 design review: the failure used to reach only
/// a log line, and the run kept waiting until the card expired).
public enum ApprovalDecisionFailureNotice: Equatable, Sendable {
    /// A 426 refused the answer: one side speaks another API version.
    /// The body is the same update-needed sentence the screens show,
    /// naming the side to update, and tapping opens that screen.
    case updateNeeded(side: UpdateSide)
    /// The answer could not be sent for any other reason. Tapping opens
    /// Approvals, where the approval still waits for the owner.
    case couldNotSend

    /// The notification's title in one locale.
    public func title(locale: Locale) -> String {
        String(
            localized: LocalizedStringResource(
                "Your answer didn’t reach Max", locale: locale, bundle: .module
            )
        )
    }

    /// The notification's body in one locale.
    public func body(locale: Locale) -> String {
        switch self {
        case .updateNeeded(let side):
            return updateNeededMessage(side: side, locale: locale)
        case .couldNotSend:
            return String(
                localized: LocalizedStringResource(
                    "Max couldn’t send your answer. Open Max to answer.",
                    locale: locale,
                    bundle: .module
                )
            )
        }
    }

    /// The user info the posted notification carries, so its tap decodes
    /// through `pushKind(userInfo:)` like every other notification.
    public func userInfo(approvalID: String) -> [String: String] {
        switch self {
        case .updateNeeded(let side):
            return [
                "kind": "approval_decision_update_needed",
                "approval_id": approvalID,
                "update_side": side == .app ? "app" : "mac",
            ]
        case .couldNotSend:
            return [
                "kind": "approval_decision_failed",
                "approval_id": approvalID,
            ]
        }
    }

    /// The request identifier for one approval's notice: stable per
    /// approval, so a second failed answer replaces the first notice
    /// instead of stacking another one beside it.
    public func requestIdentifier(approvalID: String) -> String {
        "approval-decision-failed-\(approvalID)"
    }
}

/// The notice one failed notification answer earns, or nil when the
/// owner needs no notice: a 409 means the approval is no longer
/// pending (decided on another device, or it timed out), so the run is
/// not waiting on this answer and a "could not send" notice would send
/// the owner to an Approvals list with nothing to answer. A device
/// proof failure is the caller's to show: it already opens Approvals
/// in the foreground app. Everything else reaches the owner, never
/// only a log line.
public func approvalDecisionFailureNotice(
    for error: Error
) -> ApprovalDecisionFailureNotice? {
    if error is DeviceProofFailure {
        return nil
    }
    guard let clientError = error as? MaxClientError else {
        return .couldNotSend
    }
    switch clientError {
    case .updateNeeded(let body):
        return .updateNeeded(
            side: updateNeededSide(body: body, client: .current)
        )
    case .http(let statusCode, let body):
        if statusCode == 426 {
            return .updateNeeded(
                side: updateNeededSide(body: body, client: .current)
            )
        }
        if statusCode == 409 {
            return nil
        }
        return .couldNotSend
    case .tailnetUnreachable, .invalidResponse, .invalidURL,
        .decodingFailed, .streamEndedEarly, .policy:
        return .couldNotSend
    }
}
