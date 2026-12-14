import AVFoundation
import Foundation
import os

/// The app's audio session while a reply is read aloud. `ReplySpeaker`
/// talks to this protocol so its tests can record the session changes
/// instead of hearing them.
///
/// Dictation leaves the shared session in the record category, which
/// cannot play, and the default category is muted by the silent switch.
/// The owner explicitly asked to hear a dictated reply, so speaking takes
/// the session over as playback and hands it back when it ends.
@MainActor
protocol ReplyAudioSessionControlling: AnyObject {
    /// A call or another app interrupted the session.
    var onInterruptionBegan: (@MainActor () -> Void)? { get set }
    /// The interruption ended. Dropped speech does not resume.
    var onInterruptionEnded: (@MainActor () -> Void)? { get set }
    /// The output route went away, such as headphones unplugged.
    var onRouteLost: (@MainActor () -> Void)? { get set }
    /// A new output route appeared after one was lost.
    var onRouteAvailable: (@MainActor () -> Void)? { get set }
    /// Sets the playback category and activates the session.
    func activatePlayback() throws
    /// Deactivates the session, letting other apps resume.
    func deactivatePlayback()
}

#if os(iOS)
    /// The live adapter over `AVAudioSession.sharedInstance()`.
    @MainActor
    final class SystemReplyAudioSession: ReplyAudioSessionControlling {
        var onInterruptionBegan: (@MainActor () -> Void)?
        var onInterruptionEnded: (@MainActor () -> Void)?
        var onRouteLost: (@MainActor () -> Void)?
        var onRouteAvailable: (@MainActor () -> Void)?

        private let logger = Logger(subsystem: "dev.senoldogan.max", category: "ReplySpeaker")
        private var isActive = false
        private var observers: [NSObjectProtocol] = []

        init() {
            let center = NotificationCenter.default
            observers.append(
                center.addObserver(
                    forName: AVAudioSession.interruptionNotification, object: nil, queue: .main
                ) { [weak self] notification in
                    guard let raw = notification.userInfo?[AVAudioSessionInterruptionTypeKey]
                        as? UInt,
                        let type = AVAudioSession.InterruptionType(rawValue: raw)
                    else { return }
                    Task { @MainActor in
                        switch type {
                        case .began: self?.onInterruptionBegan?()
                        case .ended: self?.onInterruptionEnded?()
                        @unknown default: break
                        }
                    }
                })
            observers.append(
                center.addObserver(
                    forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main
                ) { [weak self] notification in
                    guard let raw = notification.userInfo?[AVAudioSessionRouteChangeReasonKey]
                        as? UInt,
                        let reason = AVAudioSession.RouteChangeReason(rawValue: raw)
                    else { return }
                    Task { @MainActor in
                        switch reason {
                        case .oldDeviceUnavailable: self?.onRouteLost?()
                        case .newDeviceAvailable: self?.onRouteAvailable?()
                        default: break
                        }
                    }
                })
        }

        // Isolated: the observers are main-actor state, and Swift 6.2 refuses
        // to read them from a nonisolated deinit (iOS build of #438).
        isolated deinit {
            for observer in observers {
                NotificationCenter.default.removeObserver(observer)
            }
        }

        func activatePlayback() throws {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .spokenAudio)
            try session.setActive(true)
            isActive = true
        }

        func deactivatePlayback() {
            guard isActive else { return }
            isActive = false
            do {
                try AVAudioSession.sharedInstance()
                    .setActive(false, options: .notifyOthersOnDeactivation)
            } catch {
                logger.warning(
                    "Could not deactivate the playback audio session: \(error.localizedDescription, privacy: .public)"
                )
            }
        }
    }
#else
    /// The Mac has no app audio session to take over: the synthesizer
    /// speaks through the current output as it is.
    @MainActor
    final class SystemReplyAudioSession: ReplyAudioSessionControlling {
        var onInterruptionBegan: (@MainActor () -> Void)?
        var onInterruptionEnded: (@MainActor () -> Void)?
        var onRouteLost: (@MainActor () -> Void)?
        var onRouteAvailable: (@MainActor () -> Void)?

        func activatePlayback() throws {}

        func deactivatePlayback() {}
    }
#endif
