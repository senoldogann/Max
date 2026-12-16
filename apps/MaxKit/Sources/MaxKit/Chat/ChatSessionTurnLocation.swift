import Foundation

extension ChatSession {
    /// The location this send attaches (task 460), or nil.
    ///
    /// iPhone only, only when the engine lists `turn_location` and the
    /// owner opted in, and never for a slash send, whose route carries
    /// no location. The setting is read at send time, so turning it off
    /// on the Mac stops the next message. Any failure answers nil: the
    /// message sends without a location rather than not at all.
    func turnLocationForSend(slash: PendingSlashSend?) async -> TurnLocation? {
        #if os(iOS)
        guard slash == nil, let engine = engineInfo, engine.supports(.turnLocation),
              let setting = try? await client.turnLocationSetting(engine: engine),
              setting.enabled
        else { return nil }
        return await TurnLocationProvider.shared.current()
        #else
        return nil
        #endif
    }
}
