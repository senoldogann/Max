import Foundation

private struct NeverAskRequest: Encodable {
    var enabled: Bool
    /// Nil sends no field at all: turning the mode off tightens and
    /// needs no proof, and repeating the current state is a no-op.
    var proof: DeviceProof?
}

private struct PolicyChoiceRequest: Encodable {
    var choice: String
    /// Nil sends no field at all: tightening needs no proof, and an
    /// engine without device proof still accepts the change.
    var proof: DeviceProof?
}

/// The permission-policy routes of the engine contract: `GET /v1/policy`,
/// and `PATCH /v1/policy/categories/{id}` carrying the revision that the
/// change must match.
extension MaxClient {

    /// The engine's current policy: its revision and one row per category.
    public func policy() async throws -> PermissionPolicy {
        try await perform(.get, path: "v1/policy")
    }

    /// Stores one complete category choice and answers the whole policy with
    /// its new revision. A loosening carries the device `proof` that
    /// `createPolicyChallenge()` and the signing key produced; tightening
    /// passes nil and sends no proof field. A stale `revision`, a missing
    /// or invalid device proof or an unknown category throws
    /// `MaxClientError.policy`.
    public func setPolicyChoice(
        _ choice: PolicyChoice, for id: PolicyCategoryID, revision: Int,
        proof: DeviceProof?
    ) async throws -> PermissionPolicy {
        guard let wireChoice = choice.wireValue else {
            throw MaxClientError.policy(
                PolicyFailure(
                    statusCode: 0,
                    code: PolicyFailure.Reason.unknownChoice.rawValue,
                    message: String(
                        localized: LocalizedStringResource(
                            "This choice cannot be sent.",
                            table: permissionPolicyTable,
                            bundle: .module
                        )
                    )
                )
            )
        }
        let path = "v1/policy/categories/\(id.rawValue)"
        let body = PolicyChoiceRequest(choice: wireChoice, proof: proof)
        do {
            return try await perform(
                .patch, path: path, body: body, headers: ["If-Match": "\"\(revision)\""]
            )
        } catch let error as MaxClientError {
            throw Self.policyFailure(from: error)
        }
    }

    /// Removes one stored per-site Web rule and answers the whole
    /// policy with its new revision. Removal is tightening, so it
    /// needs no proof; the `revision` must still match, and an
    /// unknown rule or a stale revision throws `MaxClientError.policy`.
    /// Guarded by `always_allow_site`; a scheme or host outside the
    /// stored lowercase form never leaves the app.
    public func removeSiteRule(
        _ rule: SiteRule, revision: Int, engine: VersionOut
    ) async throws -> PermissionPolicy {
        try engine.require(.alwaysAllowSite)
        let hostOK = !rule.host.isEmpty && !rule.host.hasPrefix(".")
            && !rule.host.hasSuffix(".") && !rule.host.contains("..")
            && rule.host.allSatisfy { $0.isLowercase || $0.isNumber || $0 == "-" || $0 == "." }
        guard ["http", "https"].contains(rule.scheme), hostOK else {
            throw MaxClientError.invalidURL(path: "v1/policy/site-rules/\(rule.scheme)/\(rule.host)")
        }
        do {
            return try await perform(
                .delete,
                path: "v1/policy/site-rules/\(rule.scheme)/\(rule.host)",
                headers: ["If-Match": "\"\(revision)\""]
            )
        } catch let error as MaxClientError {
            throw Self.policyFailure(from: error)
        }
    }

    /// Turns the Never ask mode on or off and answers the whole policy
    /// with its new revision (task 830). Turning it on is the largest
    /// loosening the policy has, so it carries the device `proof` over
    /// `policy:never_ask`, `off` to `on`, at this `revision`; turning
    /// it off tightens, passes nil and sends no proof field. Guarded
    /// by the `never_ask` feature, so an engine without the route
    /// never receives the call. A stale revision or a missing or
    /// invalid proof throws `MaxClientError.policy`.
    public func setNeverAsk(
        _ enabled: Bool, revision: Int, proof: DeviceProof?, engine: VersionOut
    ) async throws -> PermissionPolicy {
        try engine.require(.neverAsk)
        do {
            return try await perform(
                .patch, path: "v1/policy/never-ask",
                body: NeverAskRequest(enabled: enabled, proof: proof),
                headers: ["If-Match": "\"\(revision)\""]
            )
        } catch let error as MaxClientError {
            throw Self.policyFailure(from: error)
        }
    }

    /// A policy refusal the caller handles, as the engine's own failure;
    /// any other error passes through unchanged.
    static func policyFailure(from error: MaxClientError) -> MaxClientError {
        guard case .http(let statusCode, let body) = error,
            [403, 404, 412, 422, 428].contains(statusCode),
            let failure = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))
        else {
            return error
        }
        return .policy(failure)
    }
}
