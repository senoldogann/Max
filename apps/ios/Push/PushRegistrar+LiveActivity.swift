import ActivityKit
import Foundation
import MaxKit

/// Live Activity tokens (task 617): the push-to-start token and each
/// activity's update token, uploaded to maxd so the engine can start and
/// update the activity for a run.
///
/// Observation follows the paired connection: `start` (re)starts it with
/// that connection's client, `stop` ends it. The engine's version answer
/// gates everything on the `live_activity` feature, so an older Mac is
/// never sent a token route it does not have. Tokens are secrets: they
/// are uploaded and never logged, not even in a failure line.
///
/// The token streams replay their current token to a new observer, so a
/// restart after a failed upload or a reconnect sends the latest token
/// again; within a stream uploads are sequential, so the latest wins.
extension PushRegistrar {
    /// (Re)starts observation through `client`, replacing any earlier
    /// connection's tasks. Called from `start` on every usable paired
    /// connection.
    func startLiveActivityObservation(client: MaxClient) {
        stopLiveActivityObservation()
        let generation = liveActivityGeneration
        let task = Task { [weak self] in
            guard let self else { return }
            let engine: VersionOut
            do {
                engine = try await client.serverInfo()
            } catch {
                logger.warning(
                    "live activity tokens wait, the engine version could not be read: \(error.localizedDescription)"
                )
                return
            }
            guard generation == liveActivityGeneration else { return }
            guard engine.supports(.liveActivity) else { return }
            await observeEnablement(client: client, engine: engine, generation: generation)
        }
        liveActivityTasks = [task]
    }

    /// Ends observation: every task cancelled, nothing uploads through
    /// the old connection afterwards. The stored tokens stay on maxd;
    /// unpairing forgets the device there, and switching activities off
    /// clears the start token through the enablement observer.
    func stopLiveActivityObservation() {
        liveActivityGeneration += 1
        liveActivityTasks.forEach { $0.cancel() }
        liveActivityTasks = []
        liveActivityTokenTasks.values.forEach { $0.cancel() }
        liveActivityTokenTasks = [:]
        liveActivitiesEnabled = nil
    }

    /// Watches the owner's Live Activities switch: on starts the token
    /// streams, off stops them and clears the stored start token, so
    /// maxd stops trying to start activities this phone refuses.
    private func observeEnablement(
        client: MaxClient, engine: VersionOut, generation: Int
    ) async {
        let info = ActivityAuthorizationInfo()
        await setLiveActivitiesEnabled(
            info.areActivitiesEnabled, client: client, engine: engine, generation: generation)
        for await enabled in info.activityEnablementUpdates {
            guard generation == liveActivityGeneration else { return }
            await setLiveActivitiesEnabled(
                enabled, client: client, engine: engine, generation: generation)
        }
    }

    private func setLiveActivitiesEnabled(
        _ enabled: Bool, client: MaxClient, engine: VersionOut, generation: Int
    ) async {
        guard generation == liveActivityGeneration, enabled != liveActivitiesEnabled
        else { return }
        liveActivitiesEnabled = enabled
        if enabled {
            observeStartToken(client: client, engine: engine, generation: generation)
            observeActivities(client: client, engine: engine, generation: generation)
        } else {
            liveActivityTokenTasks.values.forEach { $0.cancel() }
            liveActivityTokenTasks = [:]
            do {
                try await client.clearLiveActivityStartToken(engine: engine)
            } catch {
                logger.warning(
                    "clearing the live activity start token failed: \(error.localizedDescription)"
                )
            }
        }
    }

    /// The push-to-start token, now and on every rotation. The dict key
    /// cannot collide with an activity id, which is a UUID.
    private func observeStartToken(client: MaxClient, engine: VersionOut, generation: Int) {
        liveActivityTokenTasks["push-to-start"] = Task { [weak self] in
            var uploaded: String?
            for await token in Activity<MaxRunActivityAttributes>.pushToStartTokenUpdates {
                guard let self, generation == liveActivityGeneration else { return }
                let hex = hexPushToken(token)
                guard !hex.isEmpty, hex != uploaded else { continue }
                do {
                    try await client.registerLiveActivityStartToken(
                        hexToken: hex,
                        environment: pushEnvironment(
                            provisioningProfile: provisioningProfileData()),
                        engine: engine)
                    uploaded = hex
                } catch {
                    logger.warning(
                        "storing the live activity start token failed: \(error.localizedDescription)"
                    )
                }
            }
        }
    }

    /// Activities already up, and each one the engine starts later.
    private func observeActivities(client: MaxClient, engine: VersionOut, generation: Int) {
        for activity in Activity<MaxRunActivityAttributes>.activities {
            observe(activity, client: client, engine: engine, generation: generation)
        }
        liveActivityTokenTasks["activity-updates"] = Task { [weak self] in
            for await activity in Activity<MaxRunActivityAttributes>.activityUpdates {
                guard let self, generation == liveActivityGeneration else { return }
                observe(activity, client: client, engine: engine, generation: generation)
            }
        }
    }

    /// One activity's update token, uploaded against its run. The task
    /// removes its own entry when the stream ends with the activity,
    /// unless a restart already replaced it.
    private func observe(
        _ activity: Activity<MaxRunActivityAttributes>,
        client: MaxClient, engine: VersionOut, generation: Int
    ) {
        guard liveActivityTokenTasks[activity.id] == nil else { return }
        let runID = activity.attributes.runID
        liveActivityTokenTasks[activity.id] = Task { [weak self] in
            var uploaded: String?
            for await token in activity.pushTokenUpdates {
                guard let self, generation == liveActivityGeneration else { return }
                let hex = hexPushToken(token)
                guard !hex.isEmpty, hex != uploaded else { continue }
                do {
                    try await client.registerLiveActivityToken(
                        runID: runID, hexToken: hex,
                        environment: pushEnvironment(
                            provisioningProfile: provisioningProfileData()),
                        engine: engine)
                    uploaded = hex
                } catch {
                    logger.warning(
                        "storing a live activity token failed: \(error.localizedDescription)"
                    )
                }
            }
            if let self, generation == liveActivityGeneration {
                liveActivityTokenTasks[activity.id] = nil
            }
        }
    }
}
