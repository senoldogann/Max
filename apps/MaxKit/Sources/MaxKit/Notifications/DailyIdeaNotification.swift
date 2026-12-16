import SwiftUI

/// The setting belongs to the engine, not the device that displays it.
@MainActor
@Observable
public final class DailyIdeaNotificationSession {
    public enum Phase: Equatable {
        case loading
        case available(Bool)
        case saving(Bool)
        case unavailable
        case failed
    }

    private let fetch: @MainActor () async throws -> Bool?
    private let write: @MainActor (Bool) async throws -> Void
    private var readID = 0
    public private(set) var phase: Phase = .loading

    init(
        fetch: @escaping @MainActor () async throws -> Bool?,
        write: @escaping @MainActor (Bool) async throws -> Void
    ) {
        self.fetch = fetch
        self.write = write
    }

    public func load() async {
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

    public func setEnabled(_ enabled: Bool) async {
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

    /// A session on the engine behind `client`. It stays `.unavailable` when the
    /// engine is incompatible or does not list `daily_idea_notifications`.
    public static func live(client: MaxClient) -> DailyIdeaNotificationSession {
        DailyIdeaNotificationSession(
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
        )
    }

    /// False while the engine has not answered and when it has no such setting,
    /// so a Notifications screen shows nothing for it then.
    public var isShown: Bool {
        switch phase {
        case .loading, .unavailable: false
        case .available, .saving, .failed: true
        }
    }
}

/// The Daily Ideas switch (or, when the engine could not be read or written,
/// the reason and Try again). The Notifications screen of each app puts it in
/// its own container and gives it the toggle style.
public struct DailyIdeaNotificationRow: View {
    let session: DailyIdeaNotificationSession

    public init(session: DailyIdeaNotificationSession) {
        self.session = session
    }

    public var body: some View {
        switch session.phase {
        case .available(let enabled):
            toggle(enabled: enabled, saving: false)
        case .saving(let previous):
            toggle(enabled: previous, saving: true)
        case .failed:
            VStack(alignment: .leading, spacing: 8) {
                Text(localized("Couldn’t read or save notification settings.", table: "Notifications"))
                    .accessibilityIdentifier("daily-ideas-error")
                Button { Task { await session.load() } } label: {
                    Text(localized("Try again", table: "Shared"))
                }
                .accessibilityIdentifier("daily-ideas-retry")
            }
        case .loading, .unavailable:
            EmptyView()
        }
    }

    private func toggle(enabled: Bool, saving: Bool) -> some View {
        Toggle(isOn: Binding(
            get: { enabled },
            set: { value in Task { await session.setEnabled(value) } }
        )) {
            Text(localized("Daily Ideas", table: "Notifications"))
        }
        .disabled(saving)
        .accessibilityIdentifier("push-switch-daily-ideas")
    }
}
