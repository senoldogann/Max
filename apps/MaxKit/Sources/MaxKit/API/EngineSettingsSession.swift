import Foundation
import Observation

/// Settings → Engine: reads the engine's settings, holds what the owner is
/// editing, saves the changed keys and waits for the engine to come back.
///
/// A thin adapter: the rules (what is valid, which keys are sent, how a
/// failure reads) are the pure functions in `EngineSettings.swift`.
@MainActor
@Observable
public final class EngineSettingsSession {

    /// What the pane is doing.
    public enum Phase: Equatable, Sendable {
        /// The first read, or a read after a failure, is on its way.
        case loading
        /// The values are shown and can be edited.
        case ready
        /// A save is on its way to the engine.
        case saving
        /// The engine accepted the save and is starting again.
        case restarting
    }

    public private(set) var phase: Phase = .loading
    /// The engine's values as last read, or nil before the first read.
    public private(set) var snapshot: EngineSettingsSnapshot?
    /// What the owner is editing.
    public var draft = EngineSettingsDraft(
        provider: EngineSettingDefaults.provider, opencodeModel: "", publicURL: "",
        tailnetPortText: String(EngineSettingDefaults.tailnetPort)
    )
    /// Why the last read failed, in the owner's words, or nil.
    public private(set) var loadError: String?
    /// Why the last save did not reach the file, or nil.
    public private(set) var failure: EngineSettingsFailure?
    /// True after a save when the engine answered again with the new values.
    public private(set) var restartFinished = false
    /// True when the engine did not answer again after a save, so the owner
    /// has to start Max again.
    public private(set) var restartFailed = false
    /// True when the engine kept answering after a save but no fresh read
    /// confirmed the restart: it was never seen down and never showed the
    /// saved values (a `MAX_*` variable may win over the file). The save
    /// reached the file; whether Max restarted is not known.
    public private(set) var restartUnconfirmed = false

    private let api: EngineSettingsAPI
    /// What the draft held when it was last taken from the engine, so a later
    /// read never overwrites an edit in progress.
    @ObservationIgnored private var baseDraft: EngineSettingsDraft?
    /// The request the engine accepted and is restarting for.
    @ObservationIgnored private var savedRequest: EngineSettingsRequest?

    public init(api: EngineSettingsAPI) {
        self.api = api
    }

    /// The partial update the draft would send, or nil when it is invalid or
    /// nothing changed.
    public var pendingChange: EngineSettingsRequest? {
        draft.request(comparedTo: snapshot, restartNow: false)
    }

    /// True while the draft differs from what the engine runs.
    public var hasChanges: Bool { pendingChange != nil }

    /// Reads the settings. A failure keeps the values already shown and
    /// sets `loadError`; a read cancelled with its view leaves no message.
    public func load() async {
        if phase == .saving || phase == .restarting { return }
        do {
            let fetched = try await api.engineSettings()
            apply(fetched)
            loadError = nil
            phase = .ready
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            loadError = ownerFacingErrorText(for: error)
            phase = snapshot == nil ? .loading : .ready
        }
    }

    /// Puts the draft back to what the engine runs.
    public func discardChanges() {
        guard let snapshot else { return }
        draft = EngineSettingsDraft(snapshot: snapshot)
        baseDraft = draft
        failure = nil
    }

    /// Saves the changed keys. While a task runs the engine answers 409 and
    /// `failure` becomes `.runActive`; the owner then decides on
    /// `saveStoppingRun()`.
    public func save() async {
        guard let request = draft.request(comparedTo: snapshot, restartNow: false) else { return }
        await submit(request)
    }

    /// Saves the changed keys and restarts the engine even while a task
    /// runs; that task stops.
    public func saveStoppingRun() async {
        guard let request = draft.request(comparedTo: snapshot, restartNow: true) else { return }
        await submit(request)
    }

    /// Waits for the engine to answer again after a save, reading every
    /// `pause` up to `attempts` times. The engine may still answer for a
    /// moment before it stops, so a restart counts as finished only on a
    /// fresh read: one taken after the engine was seen down, or one
    /// showing the saved values. An old read followed by failures is not
    /// a restart. An engine that only ever answers with other values
    /// (a `MAX_*` variable may win over the file) sets
    /// `restartUnconfirmed`; one that never answers again after being
    /// seen down sets `restartFailed`.
    public func awaitRestart(attempts: Int, pause: Duration) async {
        guard phase == .restarting, let saved = savedRequest else { return }
        var sawDown = false
        var latest: EngineSettingsSnapshot?
        var confirmed: EngineSettingsSnapshot?
        for _ in 0..<attempts {
            do {
                try await Task.sleep(for: pause)
            } catch {
                return
            }
            do {
                let fetched = try await api.engineSettings()
                latest = fetched
                if sawDown || saved.isReflected(by: fetched) {
                    confirmed = fetched
                    break
                }
            } catch is CancellationError {
                return
            } catch {
                sawDown = true
            }
        }
        savedRequest = nil
        phase = .ready
        if let confirmed {
            apply(confirmed)
            loadError = nil
            restartFinished = true
        } else if sawDown {
            // Down at the end of the wait, with no fresh read after it:
            // whatever answered before it stopped proves nothing.
            restartFailed = true
        } else if let latest {
            apply(latest)
            loadError = nil
            restartUnconfirmed = true
        } else {
            restartFailed = true
        }
    }

    private func submit(_ request: EngineSettingsRequest) async {
        guard phase == .ready else { return }
        phase = .saving
        failure = nil
        restartFinished = false
        restartFailed = false
        restartUnconfirmed = false
        do {
            _ = try await api.saveEngineSettings(request)
            savedRequest = request
            phase = .restarting
        } catch is CancellationError {
            phase = .ready
        } catch {
            failure = engineSettingsFailure(error)
            phase = .ready
        }
    }

    /// Shows the engine's values, keeping an edit the owner has under way.
    private func apply(_ fetched: EngineSettingsSnapshot) {
        let incoming = EngineSettingsDraft(snapshot: fetched)
        if baseDraft == nil || draft == baseDraft {
            draft = incoming
        }
        baseDraft = incoming
        snapshot = fetched
    }
}

extension EngineSettingsRequest {
    /// True when the engine's values show every setting this request set.
    /// An empty text means "the engine's default", which the engine reports
    /// as the default itself, so it always counts as shown.
    func isReflected(by snapshot: EngineSettingsSnapshot) -> Bool {
        if let provider, snapshot.text(.provider) != provider { return false }
        if let opencodeGoModel, !opencodeGoModel.isEmpty,
            snapshot.text(.opencodeGoModel) != opencodeGoModel
        {
            return false
        }
        if let publicURL, snapshot.text(.publicURL) != publicURL { return false }
        if let tailnetPort, snapshot.integer(.tailnetPort) != tailnetPort { return false }
        return true
    }
}
