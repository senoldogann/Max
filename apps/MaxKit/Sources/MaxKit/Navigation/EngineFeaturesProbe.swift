import Foundation
import OSLog

private let settingsFeaturesLogger = Logger(
    subsystem: "dev.senoldogan.max", category: "Settings"
)

/// The optional features `GET /v1/version` lists, read once for the settings
/// lists so a row behind one is offered only where the engine has it.
///
/// A call that fails answers nil, which reads as "no features", the same as on
/// an engine that predates the list: the sheet then offers no row whose screen
/// could not load. The failure is logged by its type only, never with the URL or
/// a response body, because this runs while Max may be down.
public func readEngineFeatures(_ client: MaxClient) async -> Set<EngineFeature>? {
    do {
        return try await client.serverInfo().engineFeatures
    } catch {
        settingsFeaturesLogger.warning(
            "Could not read the engine features (\(String(reflecting: type(of: error)), privacy: .public))"
        )
        return nil
    }
}
