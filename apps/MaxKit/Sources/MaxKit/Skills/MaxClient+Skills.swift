import Foundation

private struct EditSkillRequest: Encodable {
    let revision: Int
    let title: String
    let instructions: String
}

private struct DecideSkillProposalRequest: Encodable {
    let digest: String
    let decision: SkillProposalDecision
}

private struct LiteralSkillTextRequest: Encodable {
    let text: String
}

private struct InvokeSkillRequest: Encodable {
    let skillID: String
    let revision: Int
    let text: String

    private enum CodingKeys: String, CodingKey {
        case skillID = "skill_id"
        case revision, text
    }
}

/// Callers gate these owner-device routes on the engine advertising skills
/// in `serverInfo()`. A refusal from a changed or older engine is never
/// retried on an ordinary message route.
extension MaxClient {
    public func listSkills() async throws -> [SkillSummary] {
        try await perform(.get, path: "v1/skills")
    }

    public func skill(id: String) async throws -> SkillDetails {
        try await perform(.get, path: "v1/skills/\(validatedSkillID(id))")
    }

    public func editSkill(
        id: String, revision: Int, title: String, instructions: String
    ) async throws -> SkillDetails {
        try await perform(
            .patch, path: "v1/skills/\(validatedSkillID(id))",
            body: EditSkillRequest(revision: revision, title: title, instructions: instructions)
        )
    }

    public func deleteSkill(id: String, revision: Int) async throws {
        try await performVoid(
            .delete, path: "v1/skills/\(validatedSkillID(id))",
            query: [URLQueryItem(name: "revision", value: String(revision))]
        )
    }

    public func skillProposal(id: String) async throws -> SkillProposal {
        try await perform(.get, path: "v1/skill-proposals/\(validatedSkillID(id))")
    }

    /// The digest must come from the exact proposal that the owner reviewed,
    /// not from a fresh read taken after they chose Save or Decline.
    public func decideSkillProposal(
        id: String, digest: String, decision: SkillProposalDecision
    ) async throws -> SkillProposal {
        try await perform(
            .put, path: "v1/skill-proposals/\(validatedSkillID(id))/decision",
            body: DecideSkillProposalRequest(digest: digest, decision: decision)
        )
    }

    /// Explicit Send as text for slash-leading prose. Keep it on its own
    /// route so a downgraded engine cannot accept the raw slash bytes.
    public func sendLiteralSkillText(
        conversationID: String, messageID: UUID, text: String
    ) async throws -> CreatedRun {
        let conversation = try validatedSkillID(conversationID)
        let message = messageID.uuidString.lowercased()
        _ = try validatedSkillID(message)
        return try await perform(
            .put, path: "v1/conversations/\(conversation)/literal-messages/\(message)",
            body: LiteralSkillTextRequest(text: text)
        )
    }

    /// This idempotency key and pinned revision must be reused on retry.
    /// No slash parsing, catalog re-resolution or text downgrade happens here.
    public func invokeSkill(
        conversationID: String, messageID: UUID, skillID: String, revision: Int, text: String
    ) async throws -> CreatedRun {
        let conversation = try validatedSkillID(conversationID)
        let skill = try validatedSkillID(skillID)
        let message = messageID.uuidString.lowercased()
        _ = try validatedSkillID(message)
        return try await perform(
            .put, path: "v1/conversations/\(conversation)/skill-invocations/\(message)",
            body: InvokeSkillRequest(skillID: skill, revision: revision, text: text)
        )
    }
}

/// The engine stores these IDs in compact UUIDv4 form. Accept the standard
/// hyphenated display form too, but never interpolate the incoming string.
private func validatedSkillID(_ id: String) throws -> String {
    let bytes = Array(id.utf8)
    let hyphens = [8, 13, 18, 23]
    let compact: [UInt8]
    switch bytes.count {
    case 32:
        compact = bytes
    case 36 where hyphens.allSatisfy({ bytes[$0] == 45 }):
        compact = bytes.enumerated().filter { !hyphens.contains($0.offset) }.map(\.element)
    default:
        throw SkillFailure.invalidID
    }
    guard compact.allSatisfy({ (48...57).contains($0) || (65...70).contains($0) || (97...102).contains($0) }),
          compact[12] == 52, [56, 57, 65, 66, 97, 98].contains(compact[16])
    else { throw SkillFailure.invalidID }
    return String(decoding: compact, as: UTF8.self).lowercased()
}
