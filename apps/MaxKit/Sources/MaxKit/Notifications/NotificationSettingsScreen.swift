import SwiftUI

/// The setting belongs to the engine, not the device that displays this screen.
@MainActor
@Observable
final class DailyIdeaNotificationSession {
    enum Phase: Equatable {
        case loading
        case available(Bool)
        case saving(Bool)
        case unavailable
        case failed
    }

    private let fetch: @MainActor () async throws -> Bool?
    private let write: @MainActor (Bool) async throws -> Void
    private var readID = 0
    private(set) var phase: Phase = .loading

    init(
        fetch: @escaping @MainActor () async throws -> Bool?,
        write: @escaping @MainActor (Bool) async throws -> Void
    ) {
        self.fetch = fetch
        self.write = write
    }

    func load() async {
        if case .saving = phase { return }
        readID += 1
        let id = readID
        phase = .loading
        do {
            let enabled = try await fetch()
            guard !Task.isCancelled, readID == id else { return }
            phase = enabled.map(Phase.available) ?? .unavailable
        } catch {
            guard !Task.isCancelled, readID == id else { return }
            phase = .failed
        }
    }

    func setEnabled(_ enabled: Bool) async {
        guard case .available(let previous) = phase, enabled != previous else { return }
        phase = .saving(previous)
        do {
            try await write(enabled)
            phase = .available(enabled)
        } catch {
            // The engine may have saved before the connection failed. Only a
            // fresh read can tell; neither value is safe to show as current.
            phase = .failed
        }
    }
}

public struct NotificationSettingsScreen: View {
    @State private var session: DailyIdeaNotificationSession
    @State private var attempt = 0
    @Environment(\.scenePhase) private var scenePhase

    public init(client: MaxClient) {
        _session = State(initialValue: DailyIdeaNotificationSession(
            fetch: {
                let engine = try await client.serverInfo()
                guard compatibility(server: engine, client: .current) == .ok,
                    engine.supports(.dailyIdeaNotifications)
                else { return nil }
                return try await client.dailyIdeaNotifications(engine: engine).enabled
            },
            write: { enabled in
                let engine = try await client.serverInfo()
                try await client.setDailyIdeaNotifications(enabled, engine: engine)
            }
        ))
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                switch session.phase {
                case .loading:
                    ProgressView()
                case .available(let enabled):
                    setting(enabled: enabled, saving: false)
                case .saving(let previous):
                    setting(enabled: previous, saving: true)
                case .unavailable:
                    notice("Daily Ideas notifications are unavailable.")
                case .failed:
                    notice("Couldn’t read or save notification settings.")
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .task(id: Refresh(active: scenePhase == .active, attempt: attempt)) {
            if scenePhase == .active { await session.load() }
        }
        .accessibilityIdentifier("notification-settings")
    }

    private struct Refresh: Equatable {
        let active: Bool
        let attempt: Int
    }

    private func setting(enabled: Bool, saving: Bool) -> some View {
        VStack(spacing: 0) {
            SettingsCard {
                Toggle(isOn: Binding(
                    get: { enabled },
                    set: { value in Task { await session.setEnabled(value) } }
                )) {
                    MaxTheme.text(localized("Daily Ideas", table: "Notifications"), style: .body)
                }
                .toggleStyle(.maxSwitch)
                .disabled(saving)
                .accessibilityIdentifier("notification-settings-daily-ideas")
                .settingsRowFrame()
            }
            SettingsFooter(localized("This setting applies on all your devices.", table: "Notifications"))
        }
    }

    private func notice(_ key: String.LocalizationValue) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(localized(key, table: "Notifications"), style: .body)
            Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(MaxSecondaryCapsuleStyle())
        }
    }
}
