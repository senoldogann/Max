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

/// The presentation completion handler, carried the same way: the
/// decision reads the visible chat, which lives on the main actor.
private nonisolated struct PresentationCompletion: @unchecked Sendable {
    let handler: (UNNotificationPresentationOptions) -> Void
}

extension PushRegistrar: UNUserNotificationCenterDelegate {
    /// A push that arrives in the foreground still banners: an approval
    /// waiting on the owner is worth interrupting for. The one exception
    /// is a finished run about the chat already on screen (task 229):
    /// no banner, and the chat refreshes so the reply appears in it.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        var payload: [String: Any] = [:]
        for (key, value) in notification.request.content.userInfo {
            if let key = key as? String {
                payload[key] = value
            }
        }
        let kind = pushKind(userInfo: payload)
        let completion = PresentationCompletion(handler: completionHandler)
        Task { @MainActor in
            switch pushPresentation(
                kind: kind, openConversationID: self.visibleConversationID
            ) {
            case .refreshOpenChat:
                self.onRefreshOpenChat?()
                completion.handler([])
            case .banner:
                completion.handler([.banner, .list, .sound])
            }
        }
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
        let replyText = (response as? UNTextInputNotificationResponse)?.userText
        let completion = ResponseCompletion(handler: completionHandler)
        Task { @MainActor in
            await self.respond(actionID: actionID, kind: kind, replyText: replyText)
            completion.handler()
        }
    }

    private func respond(actionID: String, kind: PushKind?, replyText: String?) async {
        switch (actionID, kind) {
        case (Self.allowActionID, .approval(let id, let summary)):
            await decide(id: id, allow: true, summary: summary)
        case (Self.denyActionID, .approval(let id, let summary)):
            await decide(id: id, allow: false, summary: summary)
        // A `where` clause, not a bare identifier in the tuple: a bare
        // name there would bind every action id and swallow the plain tap.
        case (let action, let kind) where action == notificationReplyActionID:
            // Only a finished run names a chat to answer; the category is
            // the rule, and this keeps the two in step.
            guard canReplyFromNotification(kind: kind),
                case .runFinished(let conversationID, _) = kind
            else { break }
            await reply(to: conversationID, text: replyText ?? "")
        case (UNNotificationDefaultActionIdentifier, .some(let kind)):
            open(pushDestination(for: kind))
        default:
            break
        }
    }

    /// Sends an answer typed on a finished-run notification to the chat the
    /// run wrote to (task 461), through the live connection or one made from
    /// the stored pairing, so a cold launch from the lock screen works. The
    /// entry is queued before the send: iOS gives a background action only
    /// seconds, and a process killed mid-send must not lose the answer. The
    /// entry carries its own message id, so the retry is the same message
    /// and never a second one; a refusal (a chat that is gone, a reply in
    /// flight) is final and takes the entry out again.
    private func reply(to conversationID: String, text: String) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let entry = QueuedNotificationReply(conversationID: conversationID, text: trimmed)
        replyQueue.enqueue(entry)
        do {
            let client = try decisionClient()
            try await sendNotificationReply(entry, with: client)
            replyQueue.remove(messageID: entry.messageID)
        } catch {
            logger.warning(
                "replying to chat \(conversationID, privacy: .public) from a notification failed: \(error.localizedDescription, privacy: .public)"
            )
            if notificationReplySendOutcome(for: error) == .refused {
                replyQueue.remove(messageID: entry.messageID)
            }
        }
    }

    /// Sends the replies typed on notifications that could not reach maxd,
    /// oldest first, each once, on the next usable connection.
    func flushQueuedReplies(client: MaxClient) async {
        guard !isFlushingQueuedReplies else { return }
        isFlushingQueuedReplies = true
        defer { isFlushingQueuedReplies = false }
        await replyQueue.flush { reply in
            do {
                try await sendNotificationReply(reply, with: client)
                return .delivered
            } catch {
                logger.warning(
                    "flushing a queued reply to chat \(reply.conversationID, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
                )
                return notificationReplySendOutcome(for: error)
            }
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action,
    /// through the live connection or, when the app has none yet (a
    /// background launch from the action), one made from the stored
    /// pairing. The send itself is main's: `DeviceProofFlow.live` decides
    /// through `deciding(...)`, so an allow from a device with a proof
    /// key asks for Face ID when maxd answers 403 `needs_device_proof`
    /// and a deny never does. The queue sits on top of that send: an
    /// allow is never queued without its foreground proof — a failed or
    /// cancelled proof, or a 403 `needs_device_key` (this phone has no
    /// key while another device has one), leaves the approval pending,
    /// drops any queued entry and opens Approvals, where allowing again
    /// shows the hint. Only a decision that could not reach maxd (the
    /// Mac unreachable, no pairing to build a client from) or was
    /// refused with a 426 update screen is queued in `UserDefaults` for
    /// the next usable connection, so it survives this process; the
    /// failure notice `approvalDecisionFailureNotice(for:)` decides
    /// still posts, so the owner knows it has not landed yet. Any other
    /// refusal drops the entry and posts that notice, except a 409
    /// (already decided, run ended), which is final and silent: the run
    /// is not waiting on this answer, and any stale notice comes down.
    private func decide(id: String, allow: Bool, summary: String?) async {
        let decision = QueuedApprovalDecision(approvalID: id, allow: allow, summary: summary)
        do {
            let client = try decisionClient()
            let attempt = try await send(decision, with: client)
            switch attempt.outcome {
            case .delivered:
                decisionQueue.remove(approvalID: id)
                removeApprovalDecisionFailureNotice(approvalID: id)
            case .refused:
                decisionQueue.remove(approvalID: id)
                await postOrClear(attempt.notice, approvalID: id)
            case .retryLater:
                enqueue(decision)
                await postOrClear(attempt.notice, approvalID: id)
            }
        } catch let failure as DeviceProofFailure {
            // The approval stays pending: Face ID was cancelled or the key
            // is unusable. Never queue an allow without its proof; open
            // Approvals so the owner can decide there.
            decisionQueue.remove(approvalID: id)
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
            enqueue(decision)
            await postOrClear(approvalDecisionFailureNotice(for: error), approvalID: id)
        }
    }

    /// Queues one answer; entries the cap pushes out lose their failure
    /// notices, since their answers will never be sent.
    private func enqueue(_ decision: QueuedApprovalDecision) {
        for droppedID in decisionQueue.enqueue(decision) {
            removeApprovalDecisionFailureNotice(approvalID: droppedID)
        }
    }

    /// Posts the failure notice one attempt earned, or takes a stale
    /// one down when the attempt earned none (a silent 409).
    private func postOrClear(
        _ notice: ApprovalDecisionFailureNotice?, approvalID: String
    ) async {
        if let notice {
            await post(notice, approvalID: approvalID)
        } else {
            removeApprovalDecisionFailureNotice(approvalID: approvalID)
        }
    }

    /// Sends the queued notification answers through a usable
    /// connection, oldest first, each once: delivered and refused
    /// entries leave the queue, an entry that still cannot reach maxd
    /// stays queued without blocking the others (its notice was posted
    /// when it queued, so a flush does not repost it), and expired
    /// entries drop unsent with their notices. A queued allow that
    /// needs a device proof asks for Face ID here, in the foreground
    /// connection that called `start`, naming what it approves; a
    /// failed proof drops the entry and posts the failure notice,
    /// rather than prompting again on every connection. A 409 is final
    /// and silent, and takes the queued entry's stale notice down.
    func flushQueuedDecisions(client: MaxClient) async {
        guard !isFlushingQueuedDecisions else { return }
        isFlushingQueuedDecisions = true
        defer { isFlushingQueuedDecisions = false }
        let expiredIDs = await decisionQueue.flush { decision in
            do {
                let attempt = try await send(decision, with: client)
                switch attempt.outcome {
                case .delivered:
                    removeApprovalDecisionFailureNotice(approvalID: decision.approvalID)
                case .refused:
                    await postOrClear(attempt.notice, approvalID: decision.approvalID)
                case .retryLater:
                    break
                }
                return attempt.outcome
            } catch let failure as DeviceProofFailure {
                logger.warning(
                    "queued allow for approval \(decision.approvalID, privacy: .public) needs a proof that failed: \(String(describing: failure), privacy: .public)"
                )
                await post(.couldNotSend, approvalID: decision.approvalID)
                return .refused
            } catch {
                // `send` throws only the proof failure above; anything
                // else is unexpected, so it is logged, the owner keeps a
                // notice, and the entry stays for the next connection.
                logger.error(
                    "flushing queued approval \(decision.approvalID, privacy: .public) failed unexpectedly: \(error.localizedDescription, privacy: .public)"
                )
                await post(.couldNotSend, approvalID: decision.approvalID)
                return .retryLater
            }
        }
        for expiredID in expiredIDs {
            removeApprovalDecisionFailureNotice(approvalID: expiredID)
        }
    }

    /// One send attempt: the queue outcome, and the failure notice the
    /// error earns (nil when delivered, and nil for a silent 409).
    private struct SendAttempt {
        let outcome: ApprovalDecisionSendOutcome
        let notice: ApprovalDecisionFailureNotice?
    }

    /// One send attempt through main's device-proof flow: delivered, or
    /// the queue outcome and notice its failure means. Throws only
    /// `DeviceProofFailure`, which the caller handles in the foreground
    /// and never queues.
    private func send(
        _ decision: QueuedApprovalDecision, with client: MaxClient
    ) async throws -> SendAttempt {
        let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        do {
            _ = try await flow.deciding(
                approvalID: decision.approvalID,
                allow: decision.allow,
                reason: approvalDecisionReason(summary: decision.summary),
                send: { proof in
                    try await client.decideApproval(
                        id: decision.approvalID, allow: decision.allow, proof: proof
                    )
                }
            )
            return SendAttempt(outcome: .delivered, notice: nil)
        } catch let failure as DeviceProofFailure {
            throw failure
        } catch {
            logger.warning(
                "deciding approval \(decision.approvalID, privacy: .public) from a push failed: \(error.localizedDescription, privacy: .public)"
            )
            return SendAttempt(
                outcome: approvalDecisionSendOutcome(for: error),
                notice: approvalDecisionFailureNotice(for: error)
            )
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

    /// Posts one failed answer's local notice. The identifier is stable
    /// per approval, so a repeated failure replaces the notice instead
    /// of stacking. A posting failure can only be logged: there is no
    /// second channel left to tell the owner through.
    private func post(
        _ notice: ApprovalDecisionFailureNotice, approvalID: String
    ) async {
        let content = UNMutableNotificationContent()
        content.title = notice.title(locale: .current)
        content.body = notice.body(locale: .current)
        content.sound = .default
        content.categoryIdentifier = Self.failedCategoryID
        content.userInfo = notice.userInfo(approvalID: approvalID)
        let request = UNNotificationRequest(
            identifier: notice.requestIdentifier(approvalID: approvalID),
            content: content,
            trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            logger.error(
                "posting the failed-answer notice for approval \(approvalID, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}
