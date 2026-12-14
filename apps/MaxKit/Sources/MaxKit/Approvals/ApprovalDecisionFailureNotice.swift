import Foundation

/// The notice a refused approval decision from a notification posts, so
/// the owner is told instead of the answer reaching only a log line
/// (task 501, left out of task 390's iOS scope).
///
/// A 426 is its own notice: it names the side to update, and tapping it
/// re-runs the app's connect and version check, never forcing the update
/// screen. Any other refusal opens the Approvals panel when tapped,
/// where the request can be answered again.
public enum ApprovalDecisionFailureNotice: Equatable, Sendable {
    /// maxd refused this build's API version (426): update the named side.
    case updateNeeded(side: UpdateSide)
    /// maxd refused the decision for another reason: answer it in Max.
    case openApprovals

    /// The notice's title, naming the answer that did not go through.
    public func title(allow: Bool) -> String {
        allow
            ? String(localized: "Couldn’t allow", bundle: .module)
            : String(localized: "Couldn’t deny", bundle: .module)
    }

    /// The notice's body: the update sentence for a 426, else where to
    /// answer the request again.
    public var body: String {
        switch self {
        case .updateNeeded(let side):
            return updateNeededMessage(side: side)
        case .openApprovals:
            return String(localized: "Open Max to answer this request.", bundle: .module)
        }
    }
}

/// What a notification decision's failure means for the adapter that sent
/// it: the one sorting both apps' notifiers share, so a failure is never
/// only logged and a success is the only outcome that counts as decided.
public enum ApprovalDecisionFailureOutcome: Equatable, Sendable {
    /// maxd could not be reached: queue the decision and send it after
    /// the next successful poll. No notice; the answer is not lost.
    case queueForReconnect
    /// The device proof failed: the approval stays pending, and the
    /// owner decides in the Approvals panel instead. No notice.
    case openApprovalsPanel
    /// The approval was already decided (409), on another device or by
    /// expiring: nothing to tell the owner, and no notice.
    case alreadyDecided
    /// maxd refused the decision: post this notice.
    case postNotice(ApprovalDecisionFailureNotice)
}

/// Sorts one failed notification decision into its outcome.
///
/// A connection error queues, a device proof failure opens the panel, a
/// 409 is already decided, and every other refusal posts a notice: the
/// 426 notice naming the side to update, or the open-Max notice.
public func approvalDecisionFailureOutcome(
    for error: Error
) -> ApprovalDecisionFailureOutcome {
    if isConnectionError(error) {
        return .queueForReconnect
    }
    if error is DeviceProofFailure {
        return .openApprovalsPanel
    }
    if let clientError = error as? MaxClientError {
        switch clientError {
        case .http(409, _):
            return .alreadyDecided
        case .http(426, let body), .updateNeeded(let body):
            return .postNotice(.updateNeeded(side: updateSide(forRefusalBody: body)))
        case .policy(let failure)
        where failure.reason == .needsDeviceProof || failure.reason == .needsDeviceKey:
            // A proof refusal the flow did not convert: the approval
            // stays pending and the panel is where it is answered.
            return .openApprovalsPanel
        default:
            return .postNotice(.openApprovals)
        }
    }
    return .postNotice(.openApprovals)
}

/// The notice one failed notification decision posts, or nil when the
/// failure queues, opens the panel, or was already decided.
public func approvalDecisionFailureNotice(
    for error: Error
) -> ApprovalDecisionFailureNotice? {
    guard case .postNotice(let notice) = approvalDecisionFailureOutcome(for: error) else {
        return nil
    }
    return notice
}

/// The side a 426 body asks to update: the body carries the engine's API
/// version, so a newer engine asks for this app and an older engine asks
/// for Max on the Mac. A body that does not say keeps the app side, the
/// same reading `MaxClientError.updateNeeded` words elsewhere.
private func updateSide(forRefusalBody body: String) -> UpdateSide {
    struct Envelope: Decodable {
        struct Detail: Decodable {
            let apiVersion: Int

            enum CodingKeys: String, CodingKey {
                case apiVersion = "api_version"
            }
        }

        let detail: Detail
    }
    guard let envelope = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8)) else {
        return .app
    }
    return envelope.detail.apiVersion < ClientVersion.current.apiVersion ? .mac : .app
}
