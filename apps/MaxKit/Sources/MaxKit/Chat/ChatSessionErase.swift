import Foundation

extension ChatSession {
    /// After the owner erased Max: stops this session, waits for its post
    /// and its last cache write, then deletes the cached transcript and
    /// every unsent-message journal behind them on the cache file's chain
    /// (recheck-386-r2, fix 3). The session stays discarded: it writes no
    /// cache afterwards, and the root replaces it without a handover, so
    /// neither the erased chat nor its draft reaches the next session.
    public func forgetAfterOwnerErase() async {
        await shutDown()
        await cacheStore?.forgetEverything().value
    }
}
