import Foundation
import Observation

/// The Schedules screen's schedules: loads them, creates or edits one,
/// pauses or resumes one, and deletes one.
///
/// A thin adapter over `MaxClient`: the row words are the pure
/// `scheduleWhenText`, `scheduleStatusText` and `scheduleGlyph` functions,
/// and the editor's bodies come from the pure `ScheduleDraft`.
@MainActor
@Observable
public final class SchedulesSession {
    public private(set) var schedules: [Schedule] = []
    public private(set) var isLoading = false
    public private(set) var failure: String?
    /// Whether every schedule is paused at once, or nil while unknown
    /// (not loaded yet, the engine does not list `scheduler_hold`, or the
    /// hold could not be read): the screen then shows no pause-all switch.
    public private(set) var holdPaused: Bool?
    /// Why the last hold read or write failed, kept apart from the list's
    /// `failure`: a refused hold is the switch's own error and never
    /// replaces a list error the owner is reading.
    public private(set) var holdFailure: String?
    /// True while a pause-all change is in flight.
    public private(set) var isHoldChanging = false
    /// The editor sheet's own error, kept apart from the list's `failure`
    /// so a refused create or edit does not stay on the list after Cancel.
    public private(set) var sheetFailure: String?
    /// The last create that did not answer, which an exact retry reuses
    /// so maxd makes one schedule however many times it is sent (task 761).
    private var pendingCreate: ScheduleCreateIntent?
    /// Whether the engine lists `schedule_home_chat` (task 567), from
    /// the last load's version check; false until one answers, so the
    /// editor offers no home chat against an older engine.
    public private(set) var engineHasScheduleHomeChat = false
    /// Whether the engine lists `schedule_run_now` (task 541), from the
    /// last load's version check; false until one answers, so the editor
    /// offers Run now and run history only on an engine that serves them.
    public private(set) var engineHasScheduleRunNow = false
    /// True while a Run now request is in flight.
    public private(set) var isRunningNow = false
    /// What the last Run now said: started, or queued for its turn.
    public private(set) var runNowNotice: String?
    /// Why the last Run now failed, kept apart from the list's `failure`.
    public private(set) var runNowFailure: String?
    /// Whether the engine lists the scheduler-wide hold (task 448). False
    /// until the version check answers, so an engine without the route
    /// gets no request and the screen shows no pause-all switch; the app
    /// reads the features list, never the route's 404.
    public private(set) var engineHasSchedulerHold = false
    /// The last version answer, which the hold calls take: their client
    /// methods send nothing unless it lists `scheduler_hold` (task 526).
    private var engineInfo: VersionOut?
    /// The version check answered once; a reload does not ask again.
    /// A failed check leaves it false, so the next load retries.
    private var versionChecked = false

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?
    /// Counts this session's list and hold changes. A load carries
    /// the count from when it began; an answer older than a change
    /// made in flight is dropped, not applied (task 434).
    @ObservationIgnored private var changeGeneration = 0

    private let client: MaxClient
    /// How a Full Auto loosening signs its device proof. Live against
    /// the client and this device's key; tests replace it with a stub.
    var proofFlow: DeviceProofFlow

    public init(client: MaxClient) {
        self.client = client
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
    }

    /// Loads the schedules. A second load while one is running is
    /// ignored. An answer older than a change made in flight (a
    /// schedule created, paused, edited or deleted, or the hold
    /// switched) is dropped; a cancelled load shows no failure.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        let generation = changeGeneration
        do {
            async let listed = client.listSchedules()
            async let info: VersionOut? = versionChecked ? nil : try? await client.serverInfo()
            let fetched = try await listed
            let version = await info
            guard generation == changeGeneration else {
                isLoading = false
                return
            }
            schedules = fetched
            if let version {
                engineHasScheduleHomeChat = version.supports(.scheduleHomeChat)
                engineHasSchedulerHold = version.supports(.schedulerHold)
                engineHasScheduleRunNow = version.supports(.scheduleRunNow)
                engineInfo = version
                versionChecked = true
            }
            loadedAt = .now
        } catch is CancellationError {
            isLoading = false
            return
        } catch let error as URLError where error.code == .cancelled {
            isLoading = false
            return
        } catch {
            if generation == changeGeneration {
                failure = scheduleErrorMessage(for: error)
            }
        }
        guard generation == changeGeneration else { isLoading = false; return }
        // The hold rides along behind its version feature: an engine that
        // lists no `scheduler_hold` has no route to call, so the app sends
        // nothing and the switch stays hidden. A read that fails leaves
        // the switch unknown, never at the old value, and its reason lands
        // on the hold alone: the list's own failure stays as it is.
        holdFailure = nil
        if let engineInfo, engineHasSchedulerHold {
            do {
                let paused = try await client.schedulerHold(engine: engineInfo).paused
                if generation == changeGeneration {
                    holdPaused = paused
                }
            } catch is CancellationError {
            } catch let error as URLError where error.code == .cancelled {
            } catch {
                if generation == changeGeneration {
                    holdPaused = nil
                    holdFailure = scheduleErrorMessage(for: error)
                }
            }
        } else {
            holdPaused = nil
        }
        isLoading = false
    }

    /// Pauses or resumes every schedule at once. A failure keeps the
    /// switch where the engine last stored it and lands in `holdFailure`;
    /// the list's `failure`, which may name another problem the owner is
    /// reading, is left alone.
    public func setHoldPaused(_ paused: Bool) async {
        guard !isHoldChanging, holdPaused != paused, let engineInfo else { return }
        isHoldChanging = true
        holdFailure = nil
        do {
            let stored = try await client.setSchedulerHold(paused: paused, engine: engineInfo).paused
            changeGeneration += 1
            holdPaused = stored
        } catch {
            holdFailure = scheduleErrorMessage(for: error)
        }
        isHoldChanging = false
    }

    /// Loads when the screen appears, unless the last load is younger than
    /// `screenFreshnessInterval`: switching back to the screen shows the
    /// rows already there instead of fetching and rebuilding them.
    public func loadIfStale(now: Date) async {
        guard needsReloadOnAppear(
            loadedAt: loadedAt, now: now, maxAge: screenFreshnessInterval
        ) else { return }
        await load()
    }

    /// Creates a schedule. Returns true when it was created and the sheet
    /// can close; maxd's refusal (its 422 detail) lands in `sheetFailure`.
    /// A schedule born in Full Auto is signed first (task 215), like the
    /// mode switch; Ask Risky sends no proof.
    public func create(_ spec: ScheduleSpec) async -> Bool {
        sheetFailure = nil
        let intent = scheduleCreateIntent(for: spec, pending: pendingCreate, newID: UUID.init)
        pendingCreate = intent
        // An engine that predates the intent id refuses the field (task 761).
        let intentID = engineInfo?.scheduleCreateID == true ? intent.id : nil
        do {
            let created: Schedule
            if spec.approvalMode == .fullAuto {
                created = try await proofFlow.loosening(
                    target: .newSchedule(
                        prompt: spec.prompt, cron: spec.cron, timezone: spec.timezone,
                        approvalMode: spec.approvalMode.rawValue
                    ),
                    purpose: .scheduleCreate,
                    old: "none",
                    new: spec.approvalMode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Create this schedule to run risky actions without asking", table: "Schedules",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.createSchedule(spec, proof: proof, intent: intentID)
                    }
                )
            } else {
                created = try await client.createSchedule(spec, proof: nil, intent: intentID)
            }
            pendingCreate = nil
            changeGeneration += 1
            schedules.removeAll { $0.id == created.id }
            schedules.insert(created, at: 0)
            return true
        } catch {
            sheetFailure =
                error is DeviceProofFailure
                ? looseningFailureText(for: error, locale: .current)
                : scheduleErrorMessage(for: error)
            return false
        }
    }

    /// Clears the editor sheet's error when the sheet closes.
    public func clearSheetFailure() {
        sheetFailure = nil
        runNowFailure = nil
        runNowNotice = nil
    }

    /// Runs one stored schedule once now (task 541). The engine does the
    /// gating: a hold, a paused or blocked schedule answers 409, which
    /// lands in `runNowFailure`; a start or a queued request says so in
    /// `runNowNotice`. Sends nothing on an engine without the feature.
    public func runNow(_ schedule: Schedule) async {
        guard !isRunningNow, engineHasScheduleRunNow, let engineInfo else { return }
        isRunningNow = true
        runNowFailure = nil
        runNowNotice = nil
        do {
            let started = try await client.runScheduleNow(id: schedule.id, engine: engineInfo)
            runNowNotice =
                started.state == "queued"
                ? String(
                    localized: LocalizedStringResource(
                        "It will start when its turn comes.", table: "Schedules", bundle: .module
                    )
                )
                : String(
                    localized: LocalizedStringResource(
                        "Started.", table: "Schedules", bundle: .module
                    )
                )
        } catch {
            runNowFailure = scheduleErrorMessage(for: error)
        }
        isRunningNow = false
    }

    /// One schedule's runs, newest first, for the history sheet. Empty on
    /// an engine without the feature, so the sheet never probes a 404.
    func runs(_ schedule: Schedule) async throws -> [ScheduleRun] {
        guard engineHasScheduleRunNow, let engineInfo else { return [] }
        return try await client.scheduleRuns(id: schedule.id, engine: engineInfo)
    }

    /// Pauses or resumes a schedule through `updateSchedule`.
    public func setEnabled(_ schedule: Schedule, enabled: Bool) async {
        failure = nil
        let patch = SchedulePatch(
            goalID: nil, prompt: nil, kind: nil, cron: nil, runAt: nil,
            timezone: nil, needsDesktop: nil, approvalMode: nil,
            provider: nil, enabled: enabled
        )
        do {
            replace(try await client.updateSchedule(id: schedule.id, patch))
        } catch {
            failure = scheduleErrorMessage(for: error)
        }
    }

    /// Sets how risky actions run in one schedule. Switching from Ask
    /// Risky to Full Auto loosens it, so the change is signed first
    /// (`docs/device-proof.md` section 4): a challenge, a Face ID or
    /// Touch ID prompt with no passcode fallback, then the PATCH with
    /// the proof, retried once on a 403 `needs_device_proof`.
    /// Tightening sends no proof. A failure keeps the old mode and
    /// lands in `failure`.
    public func setApprovalMode(_ schedule: Schedule, mode: ApprovalMode) async {
        guard schedule.approvalMode != mode else { return }
        failure = nil
        do {
            let updated: Schedule
            if approvalModeIsLoosening(from: schedule.approvalMode, to: mode) {
                updated = try await proofFlow.loosening(
                    target: .schedule(id: schedule.id),
                    purpose: .scheduleMode,
                    old: schedule.approvalMode.rawValue,
                    new: mode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Allow this schedule to run risky actions without asking", table: "Schedules",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.setScheduleApprovalMode(
                            scheduleID: schedule.id, mode: mode, proof: proof
                        )
                    }
                )
            } else {
                updated = try await client.setScheduleApprovalMode(
                    scheduleID: schedule.id, mode: mode, proof: nil
                )
            }
            replace(updated)
        } catch {
            failure = looseningFailureText(for: error, locale: .current)
        }
    }

    /// Edits a schedule. A content edit (prompt, kind, cron, run_at,
    /// timezone) to a schedule that is or becomes Full Auto is signed
    /// over the merged spec first (task 278), and a bare loosening
    /// signs the mode switch, exactly as maxd asks; disabling,
    /// lowering to Ask Risky and Ask Risky edits send no proof. The
    /// mode is never silently downgraded: a refused or cancelled
    /// proof leaves the schedule as it was and lands in `sheetFailure`,
    /// under the editor that sent it. Returns true when the edit was saved.
    public func update(_ schedule: Schedule, patch: SchedulePatch) async -> Bool {
        sheetFailure = nil
        let merged = mergedScheduleContent(schedule, patch)
        do {
            let updated: Schedule
            if merged.approvalMode == .fullAuto, merged.contentChanged {
                updated = try await proofFlow.loosening(
                    target: .editedSchedule(
                        id: schedule.id, prompt: merged.prompt, kind: merged.kind.rawValue,
                        cron: merged.cron, runAt: merged.runAt, timezone: merged.timezone,
                        approvalMode: merged.approvalMode.rawValue
                    ),
                    purpose: .scheduleEdit,
                    old: schedule.approvalMode.rawValue,
                    new: merged.approvalMode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Save this schedule to run risky actions without asking", table: "Schedules",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.updateSchedule(id: schedule.id, patch, proof: proof)
                    }
                )
            } else if approvalModeIsLoosening(
                from: schedule.approvalMode, to: merged.approvalMode
            ) {
                updated = try await proofFlow.loosening(
                    target: .schedule(id: schedule.id),
                    purpose: .scheduleMode,
                    old: schedule.approvalMode.rawValue,
                    new: merged.approvalMode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Allow this schedule to run risky actions without asking", table: "Schedules",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.updateSchedule(id: schedule.id, patch, proof: proof)
                    }
                )
            } else {
                updated = try await client.updateSchedule(id: schedule.id, patch, proof: nil)
            }
            replace(updated)
            return true
        } catch {
            sheetFailure =
                error is DeviceProofFailure
                ? looseningFailureText(for: error, locale: .current)
                : scheduleErrorMessage(for: error)
            return false
        }
    }

    /// Deletes a schedule through `deleteSchedule`. Returns true when it
    /// was deleted.
    public func delete(_ schedule: Schedule) async -> Bool {
        failure = nil
        do {
            try await client.deleteSchedule(id: schedule.id)
            changeGeneration += 1
            schedules.removeAll { $0.id == schedule.id }
            return true
        } catch {
            failure = scheduleErrorMessage(for: error)
            return false
        }
    }

    private func replace(_ updated: Schedule) {
        changeGeneration += 1
        guard let index = schedules.firstIndex(where: { $0.id == updated.id }) else { return }
        schedules[index] = updated
    }
}
