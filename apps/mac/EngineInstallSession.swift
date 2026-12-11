import Foundation
import MaxKit
import Observation
import SwiftUI

@MainActor
@Observable
final class EngineInstallSession {
    private(set) var stage: EngineInstallStage = .idle
    private(set) var connectionGeneration = 0

    private let worker = EngineInstaller(
        home: FileManager.default.homeDirectoryForCurrentUser,
        resources: Bundle.main.resourceURL,
        bundle: Bundle.main.bundleURL
    )

    @ObservationIgnored private var currentTask: Task<Void, Never>?

    var isReady: Bool { stage == .ready || stage == .development }
    var isBusy: Bool { stage == .preparing || stage == .starting }

    func startIfNeeded(agent: AgentRegistration) {
        guard stage == .idle || (stage == .awaitingApproval && agent.status == .enabled) else { return }
        launch(agent: agent, retry: false)
    }

    func retry(agent: AgentRegistration) {
        launch(agent: agent, retry: true)
    }

    private func launch(agent: AgentRegistration, retry: Bool) {
        guard currentTask == nil else { return }
        currentTask = Task {
            defer { currentTask = nil }
            do {
                let result = try await worker.install(retry: retry) { [weak self] stage in
                    await self?.receive(stage)
                } register: {
                    await Self.register(agent)
                }
                receive(result)
            } catch EngineInstallFailure.rolledBack(let backup) {
                receive(.restored(message(for: EngineInstallFailure.rolledBack(backup))))
            } catch {
                receive(.failed(message(for: error)))
            }
        }
    }

    private func receive(_ stage: EngineInstallStage) {
        let reconnect = shouldReconnectAfterEngineInstall(from: self.stage, to: stage)
        self.stage = stage
        if reconnect { connectionGeneration += 1 }
    }

    private static func register(_ agent: AgentRegistration) async -> AgentStatus {
        await agent.registerOnLaunch()
        return agent.status
    }

    private func message(for error: Error) -> String {
        switch error as? EngineInstallFailure {
        case .unavailableBundle:
            String(localized: "This copy of Max is incomplete. Download Max again.")
        case .busy:
            String(localized: "Max is still closing or updating. Try again in a moment.")
        case .timedOut, .prepare:
            String(localized: "Max could not install its engine. Check your internet connection and free disk space, then try again.")
        case .previousFailure:
            String(localized: "The last engine update failed. Select Try again when you are ready.")
        case .rolledBack(let backup):
            withBackup(String(localized: "The update did not start. Max restored the previous engine."), backup)
        case .firstInstallFailed(let backup):
            withBackup(String(localized: "The new engine did not start. Open the logs before trying again."), backup)
        case .olderThanDatabase:
            String(localized: "This copy of Max is older than your data, so Max kept the engine that was running. Install the latest Max to update.")
        case .databaseUnreadable:
            String(localized: "Max could not read its database, so it kept the engine that was running. Open the logs before trying again.")
        case .rollbackFailed(let backup):
            withBackup(String(localized: "Max could not restart the engine safely. Open the logs before trying again."), backup)
        case nil:
            if (error as? CocoaError)?.code == .fileWriteOutOfSpace || (error as? POSIXError)?.code == .ENOSPC {
                String(localized: "Free up some disk space, then try again.")
            } else {
                String(localized: "Max could not write its engine. Check access to Application Support, then try again.")
            }
        }
    }
    private func withBackup(_ message: String, _ backup: URL?) -> String {
        guard let backup else { return message }
        return message + "\n" + String(localized: "Database backup: \(backup.path)")
    }

}

struct EngineInstallStatusView: View {
    let session: EngineInstallSession
    let retry: () -> Void
    @Environment(\.openURL) private var openURL

    var body: some View {
        switch session.stage {
        case .idle, .ready, .development:
            EmptyView()
        case .preparing:
            ProgressView("Installing the Max engine…")
        case .starting:
            ProgressView("Starting the Max engine…")
        case .awaitingApproval:
            MaxTheme.text("Allow Max to run in the background to finish setup.", style: .caption)
        case .restored(let reason), .failed(let reason):
            VStack(alignment: .leading, spacing: 6) {
                MaxTheme.verbatim(reason, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button("Try again", action: retry)
                    Button("Open engine logs") {
                        openURL(
                            FileManager.default.homeDirectoryForCurrentUser
                                .appendingPathComponent("Library/Logs/Max")
                        )
                    }
                }
            }
        }
    }
}
