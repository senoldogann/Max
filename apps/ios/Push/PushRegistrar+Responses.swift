import Foundation
import MaxKit
import UserNotifications

/// Why an Allow or Deny from a notification had no client to send it.
enum PushDecisionError: Error, LocalizedError {
    /// This iPhone has no usable pairing to send the decision through.
    case noConnection

    var errorDescription: String? {
        "no paired connection to send the decision through"
    }
}

/// The system's completion handler for a notification response, carried to
/// the main actor so it is called there once the decision has been sent.
/// Unchecked: the handler is an Objective-C block the system lets any
/// thread call, and it is called exactly once, on the main actor.
private nonisolated struct ResponseCompletion: @unchecked Sendable {
    let handler: () -> Void
}

extension PushRegistrar: UNUserNotificationCenterDelegate {
    /// A push that arrives in the foreground still banners: an approval
    /// waiting on the owner is worth interrupting for.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    /// Allow and Deny decide the approval before the system hears back, so
    /// iOS keeps a background launch alive until the decision has left; a
    /// tap on the body opens its screen.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let actionID = response.actionIdentifier
        var payload: [String: Any] = [:]
        for (key, value) in response.notification.request.content.userInfo {
            if let key = key as? String {
                payload[key] = value
            }
        }
        let kind = pushKind(userInfo: payload)
        let completion = ResponseCompletion(handler: completionHandler)
        Task { @MainActor in
            await self.respond(actionID: actionID, kind: kind)
            completion.handler()
        }
    }

    private func respond(actionID: String, kind: PushKind?) async {
        switch (actionID, kind) {
        case (Self.allowActionID, .approval(let id, _)):
            await decide(id: id, allow: true)
        case (Self.denyActionID, .approval(let id, _)):
            await decide(id: id, allow: false)
        case (UNNotificationDefaultActionIdentifier, .some(let kind)):
            open(pushTapDestination(kind))
        default:
            break
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action,
    /// through the live connection or, when the app has none yet (a
    /// background launch from the action), one made from the stored
    /// pairing. An allow from a device with a proof key asks for Face ID
    /// when maxd answers 403 `needs_device_proof`; a deny never does. A
    /// failed or cancelled proof, or a 403 `needs_device_key` (this phone
    /// has no key while another device has one), leaves the approval
    /// pending and opens Approvals, where allowing again shows the hint.
    /// Any other failure, a 409 for an approval already decided
    /// included, is logged and posts a local notice to open Max: nothing
    /// is retried blindly against a possibly decided approval. An allow is
    /// sent only when the approval offers it (`notificationAllowDecision`).
    private func decide(id: String, allow: Bool) async {
        do {
            let client = try decisionClient()
            if allow {
                guard try await allowIsOffered(id: id, client: client) else { return }
            }
            let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
            _ = try await flow.deciding(
                approvalID: id,
                allow: allow,
                reason: approvalDecisionReason(),
                send: { proof in
                    try await client.decideApproval(id: id, allow: allow, proof: proof)
                }
            )
        } catch let failure as DeviceProofFailure {
            // The approval stays pending: Face ID was cancelled or the key
            // is unusable. Open Approvals so the owner can decide there.
            logger.warning(
                "allowing approval \(id, privacy: .public) from a push needs a proof that failed: \(String(describing: failure), privacy: .public)"
            )
            open(.approvals)
        } catch {
            logger.warning(
                "deciding approval \(id, privacy: .public) from a push failed: \(error.localizedDescription, privacy: .public)"
            )
            await postDecisionFailure(id: id, allow: allow)
        }
    }

    /// Reads the pending approvals and decides whether a push's Allow may go
    /// out. A refusal sends nothing and opens Approvals, where the card
    /// offers Deny only. A failed read throws, so the caller's failure notice
    /// tells the owner the answer did not go; it never counts as offering Allow.
    private func allowIsOffered(id: String, client: MaxClient) async throws -> Bool {
        let pending = try await client.listApprovals(
            status: .pending, limit: notificationAllowLookupLimit
        )
        switch notificationAllowDecision(approvalID: id, pending: pending) {
        case .send:
            return true
        case .refuse(let unknownCategories):
            logger.warning(
                "allowing approval \(id, privacy: .public) from a push refused, unknown categories: \(unknownCategories.joined(separator: ","), privacy: .public)"
            )
            open(.approvals)
            return false
        }
    }

    /// The live client, else the one the stored pairing makes.
    private func decisionClient() throws -> MaxClient {
        if let client { return client }
        guard case .connected(let client, _) = IOSConnection.connect() else {
            throw PushDecisionError.noConnection
        }
        return client
    }

    /// Tells the owner the answer did not reach the Mac. Tapping it opens
    /// Approvals, where the request can be answered again; a second
    /// failure for the same approval replaces the first notice.
    private func postDecisionFailure(id: String, allow: Bool) async {
        let content = UNMutableNotificationContent()
        content.title = allow
            ? String(localized: "Couldn’t allow", table: Self.table)
            : String(localized: "Couldn’t deny", table: Self.table)
        content.body = String(localized: "Open Max to answer this request.", table: Self.table)
        content.sound = .default
        content.categoryIdentifier = Self.failedCategoryID
        content.userInfo = ["kind": "approval", "approval_id": id]
        let request = UNNotificationRequest(
            identifier: "approval-failed-\(id)", content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            logger.error(
                "posting the failed-decision notice for \(id, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}
