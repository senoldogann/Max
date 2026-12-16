import MaxKit
import Observation
import SwiftUI

/// Settings → Notifications: the four push switches, kept on the Mac's
/// engine so both apps show the same values (task 334).
///
/// An approval push cannot be turned off while an approval waits: the
/// engine answers 409 and changes nothing, so the switch stays on and the
/// row shows why. A 409 or a `PushPreferenceLocked` re-reads the switches,
/// which brings back the same locked state and reason the engine kept.
struct NotificationsSettingsView: View {

    let connection: IOSConnection
    @State private var model: IOSPushPreferencesModel?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.settingsSectionGap) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .settingsHeader(
            title: String(localized: "Notifications", table: "PushMessages"),
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
        .task(id: connection.token) { await connect() }
    }

    @ViewBuilder
    private var content: some View {
        switch connection {
        case .connected(let client, _):
            if let model {
                pane(model)
            } else {
                ProgressView()
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .accessibilityLabel("Loading notifications settings")
            }
            DailyIdeasCard(client: client)
                .id(connection.token)
        default:
            SettingsFooter("Connect to your Mac to change these switches.")
                .accessibilityIdentifier("notifications-disconnected")
        }
    }

    @ViewBuilder
    private func pane(_ model: IOSPushPreferencesModel) -> some View {
        if model.isUnsupported {
            SettingsFooter(
                "This Mac's Max is older than these switches. Update Max on the Mac."
            )
            .accessibilityIdentifier("notifications-unsupported")
        } else if let preferences = model.preferences {
            SettingsCard {
                ForEach(preferences.kinds) { preference in
                    row(preference, model: model)
                    if preference.kind != preferences.kinds.last?.kind {
                        SettingsDivider()
                    }
                }
            }
            .accessibilityIdentifier("notifications-switches")
            if let notice = model.notice {
                SettingsFooter(verbatim: notice)
                    .accessibilityIdentifier("notifications-locked")
            }
            if let errorText = model.errorText {
                SettingsFooter(verbatim: errorText)
                    .accessibilityIdentifier("notifications-error")
            }
        } else if model.isLoading {
            ProgressView()
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .accessibilityLabel("Loading notifications settings")
        }
    }

    private func row(
        _ preference: PushPreference, model: IOSPushPreferencesModel
    ) -> some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            VStack(alignment: .leading, spacing: 2) {
                Toggle(isOn: binding(preference, model: model)) {
                    MaxTheme.text(title(preference.kind), style: .body)
                }
                .toggleStyle(.maxSwitch)
                .disabled(
                    preference.locked != nil || model.savingKind == preference.kind
                )
                .accessibilityIdentifier("push-switch-\(preference.kind.rawValue)")
                if preference.locked != nil {
                    MaxTheme.text(
                        "An approval is waiting, so this push stays on.", style: .caption
                    )
                    .accessibilityIdentifier("push-locked-\(preference.kind.rawValue)")
                }
            }
            Spacer(minLength: 0)
        }
        .settingsRowFrame()
    }

    /// The engine is the state: a tap saves the new value, and the reply is
    /// what the switch shows, so a refused change snaps back to the saved one.
    private func binding(
        _ preference: PushPreference, model: IOSPushPreferencesModel
    ) -> Binding<Bool> {
        Binding(
            get: { preference.enabled },
            set: { enabled in
                Task { await model.set(preference.kind, enabled: enabled) }
            }
        )
    }

    private func title(_ kind: PushPreferenceKind) -> LocalizedStringResource {
        switch kind {
        case .approval: return "Approvals"
        case .finished: return "Finished runs"
        case .blocked: return "Blocked runs"
        case .question: return "Questions"
        }
    }

    private func connect() async {
        guard case .connected(let client, _) = connection else {
            model = nil
            return
        }
        let fresh = IOSPushPreferencesModel(client: client)
        model = fresh
        await fresh.load()
    }
}

/// The Daily Ideas switch in its own card. It stays out of the screen until
/// the engine reports `daily_idea_notifications`, and its value is the engine's,
/// not this iPhone's.
private struct DailyIdeasCard: View {
    @State private var session: DailyIdeaNotificationSession
    @Environment(\.scenePhase) private var scenePhase

    init(client: MaxClient) {
        _session = State(initialValue: DailyIdeaNotificationSession.live(client: client))
    }

    var body: some View {
        VStack(spacing: 0) {
            if session.isShown {
                SettingsCard {
                    DailyIdeaNotificationRow(session: session)
                        .toggleStyle(.maxSwitch)
                        .settingsRowFrame()
                }
                .accessibilityIdentifier("notifications-daily-ideas")
                SettingsFooter(localized("This setting applies on all your devices.", table: "Notifications"))
            }
        }
        .task(id: scenePhase == .active) {
            if scenePhase == .active { await session.load() }
        }
    }
}

/// The four push switches, read from the engine and saved back to it.
///
/// The engine's version answer is fetched once; a switch move sends nothing
/// until it lists `push_preferences`. An engine that predates the switches
/// answers `EngineCapabilityMissing` (or 404): the pane then says to update
/// Max on the Mac instead of showing defaults that would not save.
@MainActor
@Observable
final class IOSPushPreferencesModel {

    private(set) var preferences: PushPreferences?
    private(set) var isLoading = false
    private(set) var savingKind: PushPreferenceKind?
    private(set) var isUnsupported = false
    private(set) var notice: String?
    private(set) var errorText: String?

    private let client: MaxClient
    private var engine: VersionOut?

    init(client: MaxClient) {
        self.client = client
    }

    func load() async {
        guard !isLoading else { return }
        isLoading = true
        errorText = nil
        notice = nil
        defer { isLoading = false }
        do {
            preferences = try await client.pushPreferences(engine: try await loadedEngine())
            isUnsupported = false
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnsupported = true
            } else {
                errorText = ownerFacingErrorText(for: error)
            }
        }
    }

    func set(_ kind: PushPreferenceKind, enabled: Bool) async {
        guard savingKind == nil else { return }
        savingKind = kind
        errorText = nil
        notice = nil
        defer { savingKind = nil }
        do {
            preferences = try await client.setPushPreference(
                kind: kind, enabled: enabled, engine: try await loadedEngine()
            )
            isUnsupported = false
        } catch is PushPreferenceLocked {
            // An approval waits: the engine changed nothing, so re-read the
            // locked state it kept and say why the switch stays on.
            notice = String(localized: "An approval is waiting, so this push stays on.")
            await reloadKeptState()
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnsupported = true
            } else if isLockedSwitch(error) {
                notice = String(localized: "An approval is waiting, so this push stays on.")
                await reloadKeptState()
            } else {
                errorText = ownerFacingErrorText(for: error)
            }
        }
    }

    /// The version answer `load()` or the first save read. Before it, the
    /// guarded routes are treated as missing, like an engine without the feature.
    private func loadedEngine() async throws -> VersionOut {
        if let engine { return engine }
        do {
            let version = try await client.serverInfo()
            engine = version
            return version
        } catch {
            if let version = engine { return version }
            throw error
        }
    }

    private func reloadKeptState() async {
        do {
            preferences = try await client.pushPreferences(engine: try await loadedEngine())
        } catch {
            if isMissingCapability(error) {
                preferences = nil
                isUnsupported = true
            } else {
                errorText = ownerFacingErrorText(for: error)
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
