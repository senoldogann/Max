import BackgroundTasks
import Foundation
import MaxKit
import UIKit
import os

/// Background updates on iOS (task 407): maxd's silent wake-ups and
/// one periodic `BGAppRefreshTask`, both running MaxKit's bounded
/// refresh. Owned by the app delegate; refresh off stops both.
@MainActor
final class IOSBackgroundRefresh {
    // Declared in Info.plist; must match or registration fails.
    static let taskIdentifier = "dev.senoldogan.max.refresh"

    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "Push")

    func register() {
        let registered = BGTaskScheduler.shared.register(
            forTaskWithIdentifier: Self.taskIdentifier, using: .main) { [weak self] task in
            let box = RefreshTaskBox(task: task)
            Task { @MainActor in self?.handle(box.task) }
        }
        if !registered { logger.error("background refresh task did not register") }
    }

    /// Schedules the next refresh a few hours out (every launch/run).
    func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: Self.taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 4 * 60 * 60)
        do {
            try BGTaskScheduler.shared.submit(request)
        } catch {
            logger.error("background refresh not scheduled: \(error.localizedDescription, privacy: .public)")
        }
    }

    /// Only a wake-up refreshes; completion is called exactly once.
    func handleRemoteNotification(
        userInfo: [AnyHashable: Any], completion: @escaping (UIBackgroundFetchResult) -> Void
    ) {
        var payload: [String: Any] = [:]
        for (key, value) in userInfo {
            if let key = key as? String { payload[key] = value }
        }
        guard let wake = backgroundWake(userInfo: payload) else {
            return completion(.noData)
        }
        let box = FetchCompletionBox(handler: completion)
        Task { @MainActor in box.handler(fetchResult(await self.refresh(wake: wake))) }
    }

    /// One periodic run: reschedule first. Expiration cancels the
    /// refresh (`.failed`); `setTaskCompleted` runs exactly once, in
    /// the work task, never in the expiration handler.
    private func handle(_ task: BGTask) {
        schedule()
        guard let refreshTask = task as? BGAppRefreshTask else {
            return task.setTaskCompleted(success: false)
        }
        let box = RefreshTaskBox(task: refreshTask)
        let work = Task { @MainActor in
            let result = await self.refresh(wake: nil)
            box.task.setTaskCompleted(success: result != .failed)
        }
        refreshTask.expirationHandler = { work.cancel() }
    }

    /// Through the current pairing, read fresh; unpaired `.noData`.
    private func refresh(wake: BackgroundWake?) async -> BackgroundRefreshResult {
        let result: BackgroundRefreshResult
        switch IOSConnection.connect() {
        case .connected(let client, _):
            result = await runBackgroundRefresh(
                wake: wake, client: client, cacheStore: .inCachesDirectory())
        case .unpaired: result = .noData
        case .offline, .unavailable: result = .failed
        }
        logger.notice("background refresh: \(String(describing: result), privacy: .public)")
        return result
    }
}

private func fetchResult(_ result: BackgroundRefreshResult) -> UIBackgroundFetchResult {
    switch result { case .newData: .newData; case .noData: .noData; case .failed: .failed }
}

/// Carried to the main actor, as `ResponseCompletion` is.
private nonisolated struct RefreshTaskBox: @unchecked Sendable {
    let task: BGTask
}

private nonisolated struct FetchCompletionBox: @unchecked Sendable {
    let handler: (UIBackgroundFetchResult) -> Void
}
