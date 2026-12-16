import Foundation

/// The APNs environment a device token belongs to, as maxd stores it with
/// the token (`PUT /v1/devices/me/push-token`): the host sends to the APNs
/// endpoint the token was issued for, so a token stored under the wrong
/// environment never receives a push.
public enum PushEnvironment: String, Sendable {
    case sandbox
    case production
}

/// Why this build's APNs environment could not be read from its embedded
/// provisioning profile. The app logs the reason and does not register
/// its token: guessing the other environment would fail every push.
public enum PushProvisioningError: Error, LocalizedError, Equatable, Sendable {
    /// The plist inside the profile could not be decoded.
    case unreadableProfile
    /// The profile bytes hold no `<?xml` ... `</plist>` range.
    case missingPlist
    /// The plist decoded but has no `Entitlements` → `aps-environment`.
    case missingEnvironment
    /// `aps-environment` is neither `development` nor `production`.
    case unknownEnvironment(String)

    public var errorDescription: String? {
        switch self {
        case .unreadableProfile:
            return "the embedded provisioning profile could not be read"
        case .missingPlist:
            return "the embedded provisioning profile holds no plist"
        case .missingEnvironment:
            return "the embedded provisioning profile names no aps-environment"
        case .unknownEnvironment(let environment):
            return "the embedded provisioning profile names an unknown "
                + "aps-environment: \(environment)"
        }
    }
}

/// The APNs environment the build this token came from belongs to, as a
/// pure function of the bytes of its `embedded.mobileprovision` (nil when
/// the build has none): APNs issues a token for the endpoint the profile's
/// `aps-environment` entitlement names, whatever the build configuration,
/// so a development-signed Release build is sandbox and a
/// distribution-signed one production. App Store and TestFlight builds
/// have no embedded profile and are production. A profile that cannot be
/// read, holds no plist, or lacks a known `aps-environment` throws its
/// named reason instead of guessing: the wrong environment fails every
/// push on the host.
public func pushEnvironment(provisioningProfile: Data?) throws -> PushEnvironment {
    guard let profile = provisioningProfile else { return .production }
    guard
        let xmlStart = profile.range(of: Data("<?xml".utf8))?.lowerBound,
        let plistEnd = profile.range(of: Data("</plist>".utf8))?.upperBound,
        xmlStart < plistEnd
    else { throw PushProvisioningError.missingPlist }
    let plist: Any
    do {
        plist = try PropertyListSerialization.propertyList(
            from: profile.subdata(in: xmlStart..<plistEnd),
            options: [],
            format: nil
        )
    } catch {
        throw PushProvisioningError.unreadableProfile
    }
    guard
        let dictionary = plist as? [String: Any],
        let entitlements = dictionary["Entitlements"] as? [String: Any],
        let environment = entitlements["aps-environment"] as? String
    else { throw PushProvisioningError.missingEnvironment }
    switch environment {
    case "development":
        return .sandbox
    case "production":
        return .production
    default:
        throw PushProvisioningError.unknownEnvironment(environment)
    }
}

/// A device token as the lowercase hex string maxd stores. An empty token
/// encodes to an empty string; the caller never sends one.
public func hexPushToken(_ token: Data) -> String {
    token.map { String(format: "%02x", $0) }.joined()
}

/// What one push is about, decoded from its payload.
///
/// The keys are the contract with maxd's push builder (task 85), fixed by
/// the lead in the post office decision on payload keys: every payload carries `kind`
/// (`approval`, `secret_request`, `owner_help`, `run_finished`, `run_blocked`,
/// `identity_changed`, `soul_changed`, `run_failed` or `schedule_disabled`) at the top
/// level, next to `aps`; an approval also carries a string
/// `approval_id`, `summary` and `title_key`, and its `aps.category` is
/// `APPROVAL` (Allow and Deny), or `APPROVAL_DENY_ONLY` (Deny only) when
/// it covers a category the oldest supported app cannot describe, or
/// `APPROVAL_OPEN` (Open and Deny, no Allow) when the card's whole stored
/// text is what the owner approves or its card has a Command row; the run
/// kinds carry a string
/// `run_id`, and a finished run also the string `conversation_id` of the
/// chat it wrote to. A finished run's `aps.category` is `RUN_FINISHED`
/// while a blocked run's is `RUN_BLOCKED`, so the lock screen hides their
/// text behind the placeholder the app registered for each category. A
/// blocked run also carries an optional integer `resets_at`, the epoch
/// second its usage window resets, when the provider said so. A desktop
/// block never carries one. Decoding lives here alone, so a key change on
/// the engine side is a one-file change.
///
/// Three kinds are the app's own local notifications, never maxd pushes:
/// an answer tapped on an approval notification that could not be sent
/// (`approval_decision_failed`), and one a 426 refused because a side is
/// outdated (`approval_decision_update_needed`, with `update_side` of
/// `app` or `mac`), both carrying the `approval_id` they answer for; and
/// a reply typed on a finished-run notification that is waiting or was
/// not sent (`notification_reply_failed`, with its `conversation_id`).
public enum PushKind: Equatable, Sendable {
    case approval(id: String, summary: String?, titleKey: ApprovalTitleKey?)
    /// A secret card waits in a chat; tapping opens that chat. The
    /// payload names the site that asked and never carries a value.
    case secretRequest(conversationID: String?)
    /// A run paused for the owner (task 249); tap opens its chat.
    case ownerHelp(conversationID: String?, runID: String?)
    /// A scheduled run finished; tapping it opens its home chat
    /// scrolled to that run (task 567). The run id is nil only from a
    /// payload that predates it, and the chat then opens at its end.
    case runFinished(conversationID: String, runID: String?)
    /// A run blocked on a used-up usage window: the reset second is nil
    /// when the provider did not say, or the block is a desktop one.
    /// The owner reads it from the blocked run's activity row, which
    /// formats the same reset from the feed; the push body stays the
    /// engine's text.
    case runBlocked(resetsAt: Int?)
    /// A run changed IDENTITY.md or SOUL.md (task 201's push, identity
    /// added by review-423): the payload carries only the fixed title's
    /// localization key and the run id, never the file's text, so a tap
    /// opens Soul and Memory on that file and the app reloads it when it
    /// becomes active.
    case identityChanged
    case soulChanged
    /// A scheduled run's first failure after a success.
    case runFailed
    /// A generic notice that the Ideas tab has new suggestions.
    case dailyIdeas
    /// Ten failures in a row switched the schedule off.
    case scheduleDisabled
    /// The owner's notification answer could not be sent; tapping opens
    /// Approvals, where the approval still waits.
    case approvalDecisionFailed(id: String)
    /// A 426 refused the owner's notification answer; tapping opens
    /// Approvals through the version gate, so the update screen shows
    /// only when it is still true.
    case approvalDecisionUpdateNeeded(id: String, side: UpdateSide)
    /// An answer typed on a finished-run notification is waiting or was
    /// not sent (task 461, `NotificationReplyNotice`); tapping opens the
    /// chat it was for.
    case notificationReplyFailed(conversationID: String)
}

/// Decodes a notification's user info into its kind, or nil when the
/// payload is not one of maxd's pushes. `kind` is always present in
/// the contract, so a payload with the `APPROVAL` category but no `kind`
/// is nil, not an approval. An approval without a string id is not
/// actionable and decodes to nil: approval ids are strings everywhere
/// else, and accepting a number would hide an engine bug. A finished run
/// without a string `conversation_id` is nil the same way: maxd has sent
/// it with every finished-run push since the first one.
public nonisolated func pushKind(userInfo: [String: Any]) -> PushKind? {
    switch userInfo["kind"] as? String {
    case "run_finished":
        return finishedKind(userInfo: userInfo)
    case "run_blocked":
        return .runBlocked(resetsAt: userInfo["resets_at"] as? Int)
    case "identity_changed":
        return .identityChanged
    case "soul_changed":
        return .soulChanged
    case "run_failed":
        return .runFailed
    case "daily_ideas":
        return .dailyIdeas
    case "schedule_disabled":
        return .scheduleDisabled
    case "approval":
        return approvalKind(userInfo: userInfo)
    case "secret_request":
        return .secretRequest(conversationID: userInfo["conversation_id"] as? String)
    case "owner_help":
        let runID = (userInfo["run_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return .ownerHelp(conversationID: userInfo["conversation_id"] as? String, runID: runID)
    case "approval_decision_failed":
        guard let id = approvalID(userInfo: userInfo) else { return nil }
        return .approvalDecisionFailed(id: id)
    case "notification_reply_failed":
        guard let id = userInfo["conversation_id"] as? String, !id.isEmpty else { return nil }
        return .notificationReplyFailed(conversationID: id)
    case "approval_decision_update_needed":
        guard let id = approvalID(userInfo: userInfo) else { return nil }
        switch userInfo["update_side"] as? String {
        case "app":
            return .approvalDecisionUpdateNeeded(id: id, side: .app)
        case "mac":
            return .approvalDecisionUpdateNeeded(id: id, side: .mac)
        default:
            return nil
        }
    default:
        return nil
    }
}

private nonisolated func finishedKind(userInfo: [String: Any]) -> PushKind? {
    guard let id = userInfo["conversation_id"] as? String, !id.isEmpty else { return nil }
    let runID = (userInfo["run_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
    return .runFinished(conversationID: id, runID: runID)
}

private nonisolated func approvalID(userInfo: [String: Any]) -> String? {
    guard let id = userInfo["approval_id"] as? String, !id.isEmpty else { return nil }
    return id
}

private nonisolated func approvalKind(userInfo: [String: Any]) -> PushKind? {
    guard let id = approvalID(userInfo: userInfo) else { return nil }
    let titleKey = (userInfo["title_key"] as? String).map(ApprovalTitleKey.init(rawValue:))
    return .approval(id: id, summary: userInfo["summary"] as? String, titleKey: titleKey)
}

/// How one notification is presented.
public enum PushPresentation: Equatable, Sendable {
    /// The usual banner (and list entry and sound).
    case banner
    /// No banner: the push is about the chat already on screen, so the
    /// chat refreshes instead and the reply simply appears in it.
    case refreshOpenChat
    /// Nothing at all: the owner is already in the app, which shows
    /// what the push is about (the chat, the activity, the list)
    /// without being interrupted for it.
    case quiet
}

/// The presentation of one notification, as a pure function of its
/// kind, whether the app is in the foreground (the iOS scene is
/// active, or the Mac app is active), and the conversation on screen
/// (nil when no chat is showing).
///
/// In the background nothing changes: everything banners, so an
/// approval, a secret card or a run paused for help still reaches
/// the lock screen and still updates the badge. In the foreground
/// nothing banners and nothing sounds, whatever the kind (task 884):
/// the card an approval, secret or help push is about is already in
/// the app the owner is looking at, so a banner over it only
/// interrupts. A finished run about the open chat refreshes it
/// instead (task 229); every other kind, including a payload that
/// does not decode, is quiet. The switch is exhaustive, so a new
/// kind must be decided here rather than inheriting a banner, and
/// until it is, it defaults quiet in the foreground.
public func pushPresentation(
    kind: PushKind?, appInForeground: Bool, openConversationID: String?
) -> PushPresentation {
    guard appInForeground else { return .banner }
    switch kind {
    case .runFinished(let conversationID, _):
        return conversationID == openConversationID ? .refreshOpenChat : .quiet
    case .approval, .secretRequest, .ownerHelp, .runBlocked,
        .identityChanged, .soulChanged, .runFailed, .dailyIdeas,
        .scheduleDisabled, .approvalDecisionFailed,
        .approvalDecisionUpdateNeeded, .notificationReplyFailed, nil:
        return .quiet
    }
}

/// Where tapping a notification takes the owner, decided here as a pure
/// function of its kind so the app adapter only opens what this returns.
public enum PushDestination: Equatable, Sendable {
    /// The profile sheet on its Approvals segment.
    case approvals
    /// The home chat a finished run wrote to, scrolled to that run
    /// when the payload names it, or the chat a secret card waits in
    /// (no run to scroll to).
    case conversation(String, runID: String?)
    /// The profile sheet on its Activity segment.
    case activity
    /// The main Ideas tab.
    case ideas
    /// The profile sheet on its Schedules segment.
    case schedules
    /// Approvals, through the version gate as `updateNoticeTapAction`
    /// decides: a tap on the notice that a 426 refused the owner's answer
    /// must not force the update-needed state, because an old notice
    /// tapped after the owner updated would drop every session on a
    /// phone and Mac that match.
    case approvalsAfterVersionGate
    /// The profile sheet on its Soul and Memory segment, with the named
    /// file open in the shared viewer once it reloads (task 276). An
    /// `identity_changed`/`soul_changed` push carries no text, so the
    /// screen shows the file
    /// the run left instead of keeping the change behind a second tap.
    /// The Mac inspector shows the same file for the same destination.
    case soulAndMemory(showing: MemoryDocumentFile)
}

/// The destination a tapped notification of this kind opens.
public func pushDestination(for kind: PushKind) -> PushDestination {
    switch kind {
    case .approval, .approvalDecisionFailed:
        return .approvals
    case .secretRequest(let conversationID):
        return conversationID.map { .conversation($0, runID: nil) } ?? .activity
    case .ownerHelp(let conversationID, let runID):
        return conversationID.map { .conversation($0, runID: runID) } ?? .activity
    case .runFinished(let conversationID, let runID):
        return .conversation(conversationID, runID: runID)
    case .notificationReplyFailed(let conversationID):
        return .conversation(conversationID, runID: nil)
    case .runBlocked, .runFailed:
        return .activity
    case .dailyIdeas:
        return .ideas
    case .scheduleDisabled:
        return .schedules
    case .approvalDecisionUpdateNeeded:
        return .approvalsAfterVersionGate
    case .identityChanged:
        return .soulAndMemory(showing: .identity)
    case .soulChanged:
        return .soulAndMemory(showing: .soul)
    }
}
