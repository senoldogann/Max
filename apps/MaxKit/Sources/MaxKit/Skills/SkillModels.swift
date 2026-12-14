import Foundation

/// A saved revision as listed in the owner-device catalog. Instructions
/// are returned only by the detail route, never by catalog discovery.
public struct SkillSummary: Decodable, Equatable, Identifiable, Sendable {
    public let id: String
    public let slug: String
    public let revision: Int
    public let title: String?

    public init(id: String, slug: String, revision: Int, title: String?) {
        self.id = id
        self.slug = slug
        self.revision = revision
        self.title = title
    }
}

public struct SkillDetails: Decodable, Equatable, Identifiable, Sendable {
    public let id: String
    public let slug: String
    public let revision: Int
    public let title: String?
    public let instructions: String?

    public init(id: String, slug: String, revision: Int, title: String?, instructions: String?) {
        self.id = id
        self.slug = slug
        self.revision = revision
        self.title = title
        self.instructions = instructions
    }
}

public struct SkillProposal: Decodable, Equatable, Identifiable, Sendable {
    public let id: String
    public let digest: String
    public let slug: String?
    public let title: String?
    public let instructions: String?
    /// An unfamiliar status is not a pending proposal and cannot be decided by the UI.
    public let status: String
    public let skillID: String?

    public init(
        id: String, digest: String, slug: String?, title: String?, instructions: String?,
        status: String, skillID: String?
    ) {
        self.id = id
        self.digest = digest
        self.slug = slug
        self.title = title
        self.instructions = instructions
        self.status = status
        self.skillID = skillID
    }

    private enum CodingKeys: String, CodingKey {
        case id, digest, slug, title, instructions, status
        case skillID = "skill_id"
    }
}

public enum SkillProposalDecision: String, Encodable, Sendable {
    case approve
    case decline
}

/// Stable refusal categories for the UI. Do not display or log raw skill
/// response bodies: validation failures can echo the original input.
public enum SkillFailure: String, Error {
    case changed = "skill_changed"
    case unavailable = "skill_unavailable"
    case proposalUnavailable = "skill_proposal_unavailable"
    case digestMismatch = "skill_digest_mismatch"
    case decisionConflict = "skill_decision_conflict"
    case slugTaken = "skill_slug_taken"
    case limit = "skill_limit"
    case invalid = "skill_invalid"
    case messageIDConflict = "message_id_conflict"
    case invalidID = "skill_invalid_id"

    public static func reason(for error: Error) -> Self? {
        if let local = error as? Self { return local }
        guard let error = error as? MaxClientError, case .http(_, let body) = error else {
            return nil
        }
        struct Envelope: Decodable {
            struct Detail: Decodable { let code: String }
            let detail: Detail
        }
        guard let envelope = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8)) else {
            return nil
        }
        return Self(rawValue: envelope.detail.code)
    }
}
