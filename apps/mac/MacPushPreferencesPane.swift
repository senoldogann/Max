import MaxKit
import Observation
import SwiftUI

/// Mac Settings → Notifications: the four push switches, which live on the
/// engine so both apps read and change the same ones (task 334).
///
/// An approval push cannot be turned off while an approval waits: the engine
/// answers 409 `approval_waiting`, writes nothing and lists that switch as
/// locked, which the row under the switch says. The row only ever shows what
/// the engine last confirmed, so a refused change snaps back and a failed
/// load offers Try again.
struct MacPushPreferencesPane: View {
    let client: MaxClient
    @State private var model = PushPreferencesModel()
    @State private var dailyIdeas: DailyIdeaNotificationSession

    init(client: MaxClient) {
        self.client = client
        _dailyIdeas = State(initialValue: DailyIdeaNotificationSession.live(client: client))
    }

    var body: some View {
        Form {
            if model.isLoading, model.preferences == nil {
                ProgressView()
                    .frame(maxWidth: .infinity)
            } else if model.isUnavailable {
                Text("This Mac's Max is older than these switches. Update Max on the Mac.")
                    .accessibilityIdentifier("push-preferences-unavailable")
            } else if model.preferences != nil {
                Section {
                    ForEach(model.rows) { row in
                        switchRow(row)
                    }
                } footer: {
                    MaxTheme.text(
                        "Choose which pushes reach your devices. An approval push stays on while an approval waits.",
                        style: .caption
                    )
                }
            }
            if dailyIdeas.isShown {
                Section {
                    DailyIdeaNotificationRow(session: dailyIdeas)
                } footer: {
                    Text(localized("This setting applies on all your devices.", table: "Notifications"))
                }
            }
            if let notice = model.notice {
                Section {
                    MaxTheme.verbatim(notice, style: .caption)
                        .accessibilityIdentifier("push-preferences-locked")
                }
            }
            if let failure = model.failure {
                Section {
                    MaxTheme.verbatim(failure, style: .caption)
                        .accessibilityIdentifier("push-preferences-failure")
                    Button("Try again") {
                        Task { await model.load(client: client) }
                    }
                    .accessibilityIdentifier("push-preferences-retry")
                }
            }
        }
        .formStyle(.grouped)
        .task { await model.load(client: client) }
        .task { await dailyIdeas.load() }
    }

    /// One switch. Its identifier carries the kind, so a UI test reads the
    /// same name for every language; its identity carries the confirmed
    /// value, so a refused change rebuilds the toggle in the on state.
    private func switchRow(_ row: PushPreferenceRow) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Toggle(
                isOn: Binding(
                    get: { row.enabled },
                    set: { enabled in
                        Task { await model.set(kind: row.kind, enabled: enabled, client: client) }
                    }
                )
            ) {
                Text(verbatim: pushPreferenceTitle(row.kind))
            }
            .disabled(row.isLocked || model.savingKind == row.kind)
            .accessibilityIdentifier("push-switch-\(row.kind.rawValue)")
            .id("\(row.kind.rawValue)-\(row.enabled)-\(row.locked?.rawValue ?? "open")")
            if row.isLocked {
                MaxTheme.text("An approval is waiting, so this push stays on.", style: .caption)
                    .accessibilityIdentifier("push-switch-\(row.kind.rawValue)-locked")
            }
        }
    }
}

/// One switch as the pane draws it: the engine's saved value and its lock,
/// mapped from the wire row so the view holds no wire type of its own.
struct PushPreferenceRow: Identifiable, Equatable {
    let kind: PushPreferenceKind
    let enabled: Bool
    let locked: PushLockReason?

    var id: String { kind.rawValue }

    /// True while an approval waits, so the approval switch stays on.
    var isLocked: Bool { locked == .approvalWaiting }
}

/// The engine's list as the rows the pane shows, in the engine's order.
func pushPreferenceRows(from preferences: PushPreferences) -> [PushPreferenceRow] {
    preferences.kinds.map {
        PushPreferenceRow(kind: $0.kind, enabled: $0.enabled, locked: $0.locked)
    }
}

/// The switch's name in the owner's language.
func pushPreferenceTitle(_ kind: PushPreferenceKind) -> String {
    switch kind {
    case .approval:
        return String(localized: "Approvals")
    case .finished:
        return String(localized: "Finished runs")
    case .blocked:
        return String(localized: "Blocked runs")
    case .question:
        return String(localized: "Questions")
    }
}

/// What the Notifications pane shows and saves.
///
/// The engine is the state: a load or a save replaces the whole list with
/// its answer. A 409 means an approval waits and nothing was written, so the
/// pane says why and reads the list again (which lists the approval switch
/// as locked); until that read lands the row stays as the engine last said.
@MainActor
@Observable
final class PushPreferencesModel {
    private(set) var preferences: PushPreferences?
    private(set) var isLoading = false
    private(set) var isUnavailable = false
    private(set) var savingKind: PushPreferenceKind?
    private(set) var failure: String?
    private(set) var notice: String?

    private var engine: VersionOut?

    var rows: [PushPreferenceRow] {
        guard let preferences else { return [] }
        return pushPreferenceRows(from: preferences)
    }

    func load(client: MaxClient) async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        notice = nil
        defer { isLoading = false }
        do {
            preferences = try await client.pushPreferences(engine: try await loadedEngine(client: client))
            isUnavailable = false
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnavailable = true
            } else {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    func set(kind: PushPreferenceKind, enabled: Bool, client: MaxClient) async {
        guard savingKind == nil else { return }
        savingKind = kind
        failure = nil
        notice = nil
        defer { savingKind = nil }
        do {
            let version = try await loadedEngine(client: client)
            preferences = try await client.setPushPreference(
                kind: kind, enabled: enabled, engine: version
            )
            isUnavailable = false
        } catch is PushPreferenceLocked {
            notice = String(localized: "An approval is waiting, so this push stays on.")
            await reload(client: client)
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnavailable = true
            } else if isLockedSwitch(error) {
                notice = String(localized: "An approval is waiting, so this push stays on.")
                await reload(client: client)
            } else {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    /// The engine's version answer, read once; before it, the guarded routes
    /// send nothing and read as missing, like an engine without the feature.
    private func loadedEngine(client: MaxClient) async throws -> VersionOut {
        if let engine { return engine }
        let version = try await client.serverInfo()
        engine = version
        return version
    }

    /// Reads the list after a 409 so the approval row shows its lock; a
    /// failed read keeps the last confirmed list, which still shows on.
    private func reload(client: MaxClient) async {
        do {
            preferences = try await client.pushPreferences(engine: try await loadedEngine(client: client))
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnavailable = true
            } else {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    private func isMissingCapability(_ error: Error) -> Bool {
        if error is EngineCapabilityMissing { return true }
        if case MaxClientError.http(let statusCode, _) = error { return statusCode == 404 }
        return false
    }

    private func isLockedSwitch(_ error: Error) -> Bool {
        if case MaxClientError.http(let statusCode, _) = error { return statusCode == 409 }
        return false
    }
}
