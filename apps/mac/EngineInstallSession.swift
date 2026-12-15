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
            } catch let failure as EngineInstallFailure {
                // A rollback that stopped part-way — blocked on its files or
                // failed outright — keeps its recovery files, so the stage
                // itself carries the way out: the folder, then a retry
                // after repair. It is never a plain failure with only a
                // generic message and a retry that re-runs into the block.
                switch failure {
                case .recoveryBlocked, .recoveryFilesUnavailable, .rollbackFailed:
                    receive(.recoveryBlocked(message(for: failure)))
                default:
                    receive(.failed(message(for: failure)))
                }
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
            withBackup(String(localized: "Max could not finish restoring the previous engine. Your recovery files were kept."), backup)
        case .recoveryBlocked(let reason, let backup, let engineStopped):
            withBackup(recoveryMessage(reason, engineStopped: engineStopped), backup)
        case .recoveryFilesUnavailable(let backup, let engineStopped):
            withBackup(recoveryMessage(.backupMissing, engineStopped: engineStopped), backup)
        case nil:
            if (error as? CocoaError)?.code == .fileWriteOutOfSpace || (error as? POSIXError)?.code == .ENOSPC {
                String(localized: "Free up some disk space, then try again.")
            } else {
                String(localized: "Max could not write its engine. Check access to Application Support, then try again.")
            }
        }
    }
    var recoveryFolder: URL? {
        let folder = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Max")
        guard let info = try? folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]),
              info.isDirectory == true, info.isSymbolicLink == false else { return nil }
        return folder
    }

    private func recoveryMessage(_ reason: EngineRollbackError, engineStopped: Bool) -> String {
        let reasonText = switch reason {
        case .backupMissing:
            String(localized: "Max could not find the database backup needed for recovery.")
        case .backupUnusable, .databaseNotRestored, .restoreNotVerifiable:
            String(localized: "Max could not verify the restored database. Your recovery files were kept.")
        case .databaseOriginUnknown:
            String(localized: "Max could not identify which database belongs to the previous engine.")
        case .invalidMarker:
            String(localized: "Max could not read its recovery record. Your recovery files were kept.")
        case .treeNotMoved:
            String(localized: "Max could not move its engine files to finish recovery. Your recovery files were kept.")
        case .treesConflict:
            String(localized: "Max found two copies of its previous engine and stopped recovery to protect your data. Your recovery files were kept.")
        default:
            String(localized: "Max could not finish engine recovery. Check the engine logs before trying again.")
        }
        if engineStopped {
            return reasonText + "\n" + String(localized: "Max stopped the engine to protect your data.")
        }
        return reasonText
    }

    private func withBackup(_ message: String, _ backup: URL?) -> String {
        guard let backup,
              let info = try? backup.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]),
              info.isRegularFile == true, info.isSymbolicLink == false else { return message }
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
        case .restored(let reason), .failed(let reason), .recoveryBlocked(let reason):
            VStack(alignment: .leading, spacing: 6) {
                MaxTheme.verbatim(reason, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    if session.stage.isRecoveryBlocked {
                        if let folder = session.recoveryFolder {
                            Button("Open Recovery Folder") { openURL(folder) }
                                .accessibilityIdentifier("engine-open-recovery-folder")
                        }
                        Button("Try again after repair", action: retry)
                    } else {
                        Button("Try again", action: retry)
                    }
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
