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
    /// pending and opens Approvals, where allowing again shows the hint;
    /// it is never queued, because a later send would need the same
    /// foreground proof. A decision that could not reach a maxd that can
    /// answer (the Mac unreachable, a 426 update screen, no pairing to
    /// build a client from) is queued in `UserDefaults` and sent on the
    /// next usable connection, so it survives this process; the failure
    /// notice still posts, so the owner knows it has not landed yet. A
    /// refusal, a 409 for an approval already decided included, drops
    /// any queued entry and posts the same notice.
    private func decide(id: String, allow: Bool) async {
        let decision = QueuedApprovalDecision(approvalID: id, allow: allow)
        do {
            let client = try decisionClient()
            switch try await send(decision, with: client) {
            case .delivered:
                decisionQueue.remove(approvalID: id)
                removeDecisionFailureNotice(id: id)
            case .refused:
                decisionQueue.remove(approvalID: id)
                await postDecisionFailure(id: id, allow: allow)
            case .retryLater:
                decisionQueue.enqueue(decision)
                await postDecisionFailure(id: id, allow: allow)
            }
        } catch let failure as DeviceProofFailure {
            // The approval stays pending: Face ID was cancelled or the key
            // is unusable. Open Approvals so the owner can decide there.
            logger.warning(
                "allowing approval \(id, privacy: .public) from a push needs a proof that failed: \(String(describing: failure), privacy: .public)"
            )
            open(.approvals)
        } catch {
            // No client could be built from the stored pairing: queue
            // the answer for the next usable connection instead of
            // losing it with this process.
            logger.warning(
                "deciding approval \(id, privacy: .public) from a push failed: \(error.localizedDescription, privacy: .public)"
            )
            decisionQueue.enqueue(decision)
            await postDecisionFailure(id: id, allow: allow)
        }
    }

    /// Sends the queued notification answers through a usable
    /// connection, oldest first, each once: delivered and refused
    /// entries leave the queue, and the first answer that still cannot
    /// reach maxd stops the pass with the rest queued. A queued allow
    /// that needs a device proof asks for Face ID here, in the
    /// foreground connection that called `start`; a failed proof drops
    /// the entry and posts the failure notice, rather than prompting
    /// again on every connection.
    func flushQueuedDecisions(client: MaxClient) async {
        guard !isFlushingQueuedDecisions, !decisionQueue.pending().isEmpty else { return }
        isFlushingQueuedDecisions = true
        defer { isFlushingQueuedDecisions = false }
        await decisionQueue.flush { decision in
            do {
                let outcome = try await send(decision, with: client)
                if outcome == .delivered {
                    removeDecisionFailureNotice(id: decision.approvalID)
                }
                return outcome
            } catch let failure as DeviceProofFailure {
                logger.warning(
                    "queued allow for approval \(decision.approvalID, privacy: .public) needs a proof that failed: \(String(describing: failure), privacy: .public)"
                )
                await postDecisionFailure(id: decision.approvalID, allow: decision.allow)
                return .refused
            } catch {
                // `send` throws only the proof failure above.
                return .retryLater
            }
        }
    }

    /// One send attempt: delivered, or the queue outcome its failure
    /// means. Throws only `DeviceProofFailure`, which the caller
    /// handles in the foreground and never queues.
    private func send(
        _ decision: QueuedApprovalDecision, with client: MaxClient
    ) async throws -> ApprovalDecisionSendOutcome {
        let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        do {
            _ = try await flow.deciding(
                approvalID: decision.approvalID,
                allow: decision.allow,
                reason: approvalDecisionReason(),
                send: { proof in
                    try await client.decideApproval(
                        id: decision.approvalID, allow: decision.allow, proof: proof
                    )
                }
            )
            return .delivered
        } catch let failure as DeviceProofFailure {
            throw failure
        } catch {
            logger.warning(
                "deciding approval \(decision.approvalID, privacy: .public) from a push failed: \(error.localizedDescription, privacy: .public)"
            )
            return approvalDecisionSendOutcome(for: error)
        }
    }

    /// Takes down the failure notice for an approval whose queued
    /// answer has now landed.
    private func removeDecisionFailureNotice(id: String) {
        UNUserNotificationCenter.current().removeDeliveredNotifications(
            withIdentifiers: ["approval-failed-\(id)"]
        )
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
