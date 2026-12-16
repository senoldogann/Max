import Foundation
import Observation

/// Sends one approval decision by bearer alone (task 717): no proof field,
/// no signing and no biometric prompt.
public func decideApprovalByBearer(
    client: MaxClient, id: String, allow: Bool, scope: ApprovalScope? = nil,
    timeout: TimeInterval? = nil
) async throws -> Approval {
    try await client.decideApproval(
        id: id, allow: allow, scope: scope, proof: nil, timeout: timeout
    )
}

/// Sends one approval decision: by bearer alone, except for the one
/// choice that still loosens (task 246). `offered` is the exact
/// `scheme://host` the card offered when the owner chose always-allow,
/// or nil for a plain Allow or Deny. Only when the engine lists the
/// `always_allow_site` feature is the rule created, behind one device
/// proof bound to `allowed+site_rule:{scheme}://{host}`; without the
/// feature the choice is a plain bearer allow.
public func decideApprovalByBearerOrSiteRule(
    client: MaxClient, proofFlow: DeviceProofFlow, id: String, allow: Bool,
    scope: ApprovalScope?, offered: String?
) async throws -> Approval {
    guard let offered else {
        return try await decideApprovalByBearer(
            client: client, id: id, allow: allow, scope: scope, timeout: nil
        )
    }
    let engine = try await client.serverInfo()
    guard engine.supports(.alwaysAllowSite) else {
        return try await decideApprovalByBearer(
            client: client, id: id, allow: allow, scope: scope, timeout: nil
        )
    }
    return try await proofFlow.alwaysAllowingSite(
        approvalID: id, site: offered, reason: alwaysAllowSiteReason(site: offered),
        send: { proof in
            try await client.decideApproval(
                id: id, allow: allow, scope: scope, proof: proof, alwaysAllowSite: true,
                engine: engine, timeout: nil
            )
        }
    )
}

/// The approvals list: what is waiting for the owner, and the decided history.
///
/// A thin adapter: the rows arrive from `MaxClient`, the history merge is the
/// pure `mergedApprovalHistory`, and the screen reads plain state.
@MainActor
@Observable
public final class ApprovalsSession {
    /// The approvals still waiting for a decision, newest first.
    public private(set) var pending: [Approval] = []
    /// The allowed, denied and expired approvals merged, newest first.
    public private(set) var history: [Approval] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// Why the last fetch or decision failed, or nil.
    public private(set) var errorText: String?
    /// True once a fetch has finished, so the screen can tell an empty
    /// history from an unloaded one.
    public private(set) var hasLoaded = false
    /// The approvals whose decision is on its way to maxd, so their buttons rest.
    public private(set) var decidingIDs: Set<String> = []

    private let client: MaxClient
    /// How an always-allow-site decision signs its device proof (task 246).
    /// Live against the client and this device's key; tests replace it.
    var proofFlow: DeviceProofFlow

    public init(client: MaxClient) {
        self.client = client
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
    }

    /// Fetches the pending approvals and the three history statuses. A failure
    /// keeps the rows already shown and sets `errorText`.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        errorText = nil
        do {
            try await fetch()
        } catch {
            errorText = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }

    /// Sends the owner's decision for one pending approval by bearer alone
    /// (task 717): no proof, no signing, no biometric prompt. Then reloads so
    /// the row moves into the history. A failure reloads too, because maxd
    /// may have settled the approval another way, and keeps the app's own
    /// words for it on screen.
    public func decide(
        id: String, allow: Bool, scope: ApprovalScope?, alwaysAllowSite: Bool
    ) async {
        guard let approval = pending.first(where: { $0.id == id }),
            !decidingIDs.contains(id)
        else {
            return
        }
        // As on the chat card: the rule is stored only for the offer
        // this row carries, and only behind the engine's feature
        // (task 246); without it the choice is a plain allow.
        let offered = alwaysAllowSite && allow ? approval.alwaysAllowSite : nil
        decidingIDs.insert(id)
        var failure: String?
        do {
            _ = try await decideApprovalByBearerOrSiteRule(
                client: client, proofFlow: proofFlow, id: id, allow: allow,
                scope: approvalDecisionScope(
                    offered: approval.scopeOffered, allow: allow, requested: scope
                ),
                offered: offered
            )
            playHaptic(allow ? .approvalAllowed : .approvalDenied)
            removeApprovalDecisionFailureNotice(approvalID: id)
            removeQueuedApprovalDecision(approvalID: id)
        } catch {
            failure = approvalDecisionErrorText(for: error)
        }
        decidingIDs.remove(id)
        await load()
        if let failure {
            errorText = failure
        }
    }

    /// How many pending approvals one load asks for.
    private static let pendingPageLimit = 30

    private func fetch() async throws {
        // One request for the history statuses: maxd lists every status in
        // one call, newest first across them, so the limit covers all three.
        // The old four-request load read 30 rows per status; 90 keeps that.
        async let pendingRows = client.listApprovals(
            status: .pending, limit: Self.pendingPageLimit
        )
        async let historyRows = client.listApprovals(
            statuses: [.allowed, .denied, .expired], limit: 90
        )
        pending = try await pendingRows
        await removeStaleApprovalDecisionFailureNotices(
            pendingApprovalIDs: pending.map(\.id), pendingLimit: Self.pendingPageLimit
        )
        history = mergedApprovalHistory([try await historyRows])
        hasLoaded = true
    }
}
