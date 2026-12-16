import Foundation

/// How one save of an Identity, Soul or Memory document ended, sorted so the
/// editor and the rename pencil word it from the same decision (review-423).
public enum MemorySaveOutcome: Equatable, Sendable {
    case saved
    /// 409: the file changed on the Mac since it was loaded.
    case conflict
    /// 413: over the file's size limit (8 KB for IDENTITY.md, 64 KB otherwise).
    case tooLarge
    /// 422: the engine refused the text (an empty IDENTITY.md or SOUL.md).
    case rejected
    /// The Mac could not be reached: this device offline, the Mac not
    /// answering, Tailscale off here, or a timeout.
    case unreachable(OwnerFacingFailure)
    /// Anything else the engine or the client failed on.
    case failed
    /// Nothing was sent: a load or save was in flight, a conflict is
    /// unresolved, or there is no loaded document to save against.
    case notSent
}

/// Sorts a failed `writeMemory` call into a save outcome.
public func memorySaveOutcome(for error: Error) -> MemorySaveOutcome {
    if let clientError = error as? MaxClientError, case .http(let status, _) = clientError {
        switch status {
        case 409: return .conflict
        case 413: return .tooLarge
        case 422: return .rejected
        default: break
        }
    }
    let failure = ownerFacingFailure(for: error)
    switch failure {
    case .deviceOffline, .macNotAnswering, .tailnetUnreachable, .timedOut:
        return .unreachable(failure)
    case .notPaired, .updateNeeded, .unreadableAnswer, .notFound, .busy, .engineFailed, .other:
        return .failed
    }
}

/// The editor's message for a save outcome: a conflict keeps the draft and
/// offers a reload, an oversized file and an empty IDENTITY.md or SOUL.md
/// name their cause, and any other failure keeps the draft. Nil on success
/// or when nothing was sent.
public func memorySaveIssue(_ outcome: MemorySaveOutcome, file: MemoryDocumentFile) -> String? {
    switch outcome {
    case .saved, .notSent:
        return nil
    case .conflict:
        return String(localized: "Max changed this file while you were editing.", table: "Memory", bundle: .module)
    case .tooLarge where file == .identity:
        return String(localized: "Identity is over 8 KB. Shorten it before saving.", table: "Memory", bundle: .module)
    case .tooLarge:
        return String(localized: "This file is over 64 KB. Shorten it before saving.", table: "Memory", bundle: .module)
    case .rejected where file == .identity:
        return String(localized: "Identity can’t be empty.", table: "Memory", bundle: .module)
    case .rejected where file == .soul:
        return String(localized: "Soul can’t be empty.", table: "Memory", bundle: .module)
    case .rejected, .unreachable, .failed:
        return String(localized: "Couldn’t save. Your draft is still here.", table: "Memory", bundle: .module)
    }
}

/// What a rename does after one save.
public enum IdentityRenameStep: Equatable, Sendable {
    /// Stop and show the outcome.
    case finish
    /// The file changed meanwhile: reload it and write the name into the
    /// fresh text once more, so the other change is kept.
    case reloadAndRetry
}

/// A conflict is retried once on the reloaded file; a second conflict, and
/// every other outcome, ends the rename.
public func identityRenameStep(after outcome: MemorySaveOutcome, retried: Bool) -> IdentityRenameStep {
    outcome == .conflict && !retried ? .reloadAndRetry : .finish
}

/// The line shown under the name when a rename did not land, or nil when
/// it did (or never started). A rename has no draft to keep, so these say
/// what to do next instead of the editor's "your draft is still here".
public func identityRenameNotice(_ outcome: MemorySaveOutcome) -> String? {
    switch outcome {
    case .saved, .notSent:
        return nil
    case .conflict:
        return String(
            localized: "Max changed Identity at the same time. Reload, then rename again.",
            table: "Memory",
            bundle: .module
        )
    case .tooLarge:
        return String(
            localized: "Identity is over 8 KB. Shorten it in Edit, then rename again.",
            table: "Memory",
            bundle: .module
        )
    case .unreachable(let failure):
        let reason = ownerFacingText(for: failure)
        return String(localized: "Couldn’t rename. \(reason)", table: "Memory", bundle: .module)
    case .rejected, .failed:
        return String(localized: "Couldn’t rename. Try again.", table: "Memory", bundle: .module)
    }
}

/// Whether the rename pencil is enabled: only on a loaded IDENTITY.md the
/// engine serves, with no load or save in flight, no draft open in the
/// editor (a rename would replace it), and no unresolved conflict (a save
/// would be refused until the file is reloaded).
public func identityRenameEnabled(
    hasDocument: Bool, working: Bool, editing: Bool, conflict: Bool, unsupported: Bool
) -> Bool {
    hasDocument && !working && !editing && !conflict && !unsupported
}

/// Whether the name row offers Reload: a conflict outside the editor, which
/// only a fresh load clears.
public func identityRenameOffersReload(conflict: Bool, editing: Bool) -> Bool {
    conflict && !editing
}

/// The line under the name: the session's last load or save issue while a
/// document is shown and no draft is open. A load with nothing to show is
/// reported under the cards instead, and the editor shows its own issue.
public func identityNameNotice(issue: String?, hasDocument: Bool, editing: Bool) -> String? {
    hasDocument && !editing ? issue : nil
}
