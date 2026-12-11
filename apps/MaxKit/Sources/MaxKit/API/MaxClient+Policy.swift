import Foundation

private struct PolicyChoiceRequest: Encodable {
    var choice: String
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
    /// its new revision. A stale `revision`, a missing device proof or an
    /// unknown category throws `MaxClientError.policy`.
    public func setPolicyChoice(
        _ choice: PolicyChoice, for id: PolicyCategoryID, revision: Int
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
        let body = PolicyChoiceRequest(choice: wireChoice)
        do {
            return try await perform(
                .patch, path: path, body: body, headers: ["If-Match": "\"\(revision)\""]
            )
        } catch let error as MaxClientError {
            throw Self.policyFailure(from: error)
        }
    }

    /// A policy refusal the caller handles, as the engine's own failure;
    /// any other error passes through unchanged.
    static func policyFailure(from error: MaxClientError) -> MaxClientError {
        guard case .http(let statusCode, let body) = error,
            [403, 412, 422, 428].contains(statusCode),
            let failure = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))
        else {
            return error
        }
        return .policy(failure)
    }
}
