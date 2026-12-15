import Foundation
import Observation

/// The UserDefaults key that remembers the owner skipped the name question on
/// this device, so it is asked once and never again. The owner can still write
/// the notes by hand on the Memory screen.
public let ownerNotesSkippedKey = "ownerNotesSkipped"

/// The onboarding question "What should I call you?": whether to ask, and
/// writing the answer into MEMORY.md through the owner's memory API.
///
/// It asks only when MEMORY.md has no "Owner" heading and the owner has not
/// skipped. The write is the owner's own compare-and-swap: it reads the file,
/// adds the section and saves against the digest it read. A 409 means Max or
/// the owner changed the file in between, so it reads again (the new text may
/// already hold the notes) and tries once more, never overwriting.
@MainActor
@Observable
public final class OwnerNotesSession {
    public enum Stage: Equatable, Sendable {
        /// Not decided yet, or the check could not reach the engine.
        case checking
        /// Nothing to ask: the notes exist or the owner skipped.
        case hidden
        case asking
        case saving
    }

    public private(set) var stage = Stage.checking
    /// Why the last save failed, in the owner's words, or nil.
    public private(set) var issue: String?

    private let client: MaxClient
    private let defaults: UserDefaults

    public init(client: MaxClient, defaults: UserDefaults) {
        self.client = client
        self.defaults = defaults
    }

    /// Reads MEMORY.md and decides whether to ask. A failed read leaves the
    /// stage at `checking`, so the form never shows over an engine that is
    /// not answering, and a later call can decide.
    public func start() async {
        guard stage == .checking else { return }
        if defaults.bool(forKey: ownerNotesSkippedKey) {
            stage = .hidden
            return
        }
        do {
            let document = try await client.readMemory(file: .memory)
            guard stage == .checking else { return }
            stage = memoryHasOwnerNotes(content: document.content) ? .hidden : .asking
        } catch {
            // Stays `checking`: nothing is asked until the engine answers.
        }
    }

    /// Saves the answers. Without a usable name nothing is written and the
    /// owner is told why.
    public func submit(name: String, addressForm: OwnerAddressForm?) async {
        guard stage == .asking else { return }
        guard let cleanName = ownerNotesName(fromInput: name) else {
            issue = String(localized: "Enter a name, or skip.", table: "Memory", bundle: .module)
            return
        }
        stage = .saving
        issue = nil
        let section = ownerNotesSection(name: cleanName, addressForm: addressForm)
        do {
            try await appendSection(section)
            stage = .hidden
        } catch MaxClientError.http(let status, _) where status == 413 {
            issue = String(localized: "Memory is over 64 KB. Shorten it before saving.", table: "Memory", bundle: .module)
            stage = .asking
        } catch MaxClientError.http(let status, _) where status == 409 {
            issue = String(localized: "Max changed this file. Try again.", table: "Memory", bundle: .module)
            stage = .asking
        } catch {
            issue = ownerFacingErrorText(for: error)
            stage = .asking
        }
    }

    /// Closes the question for good on this device.
    public func skip() {
        defaults.set(true, forKey: ownerNotesSkippedKey)
        issue = nil
        stage = .hidden
    }

    /// Adds the section to a fresh read of MEMORY.md; one more read and try
    /// when the file changed under the save.
    private func appendSection(_ section: String) async throws {
        for attempt in 1...2 {
            let document = try await client.readMemory(file: .memory)
            if memoryHasOwnerNotes(content: document.content) { return }
            do {
                _ = try await client.writeMemory(
                    file: .memory,
                    content: memoryAddingOwnerNotes(content: document.content, section: section),
                    baseSHA256: document.sha256
                )
                return
            } catch MaxClientError.http(let status, _) where status == 409 && attempt == 1 {
                continue
            }
        }
    }
}
