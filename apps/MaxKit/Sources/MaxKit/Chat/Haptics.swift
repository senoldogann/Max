import Foundation
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

/// One moment the apps answer with a tap on the owner's wrist or finger
/// (task 462): an approval decided, a reply finished, and push-to-talk
/// starting and ending. Nothing else plays haptics.
public enum HapticEvent: Equatable, Sendable {
    case approvalAllowed
    case approvalDenied
    case replyFinished
    case pushToTalkStarted
    case pushToTalkEnded
}

/// The system feel an event maps to, before a platform turns it into its
/// own generator call.
public enum HapticStyle: Equatable, Sendable {
    case success
    case warning
    case selection
}

/// The feel for one event: an allowed approval and a finished reply are
/// successes, a denial warns, and push-to-talk's edges are selection taps.
public func hapticStyle(for event: HapticEvent) -> HapticStyle {
    switch event {
    case .approvalAllowed, .replyFinished:
        return .success
    case .approvalDenied:
        return .warning
    case .pushToTalkStarted, .pushToTalkEnded:
        return .selection
    }
}

/// Plays haptics. The sessions that hold one run on the main actor, and the
/// system generators want the main thread; tests replace it with a recorder.
@MainActor
public protocol HapticFeedback {
    func play(_ event: HapticEvent)
}

/// The live feedback: notification generators on iOS, the trackpad's
/// haptic patterns on the Mac. A Mac without a haptic trackpad simply
/// feels nothing.
public struct SystemHaptics: HapticFeedback {
    public init() {}

    public func play(_ event: HapticEvent) {
        let style = hapticStyle(for: event)
        #if os(iOS)
            switch style {
            case .success:
                UINotificationFeedbackGenerator().notificationOccurred(.success)
            case .warning:
                UINotificationFeedbackGenerator().notificationOccurred(.warning)
            case .selection:
                UISelectionFeedbackGenerator().selectionChanged()
            }
        #elseif os(macOS)
            let pattern: NSHapticFeedbackManager.FeedbackPattern =
                switch style {
                case .success: .alignment
                case .warning: .levelChange
                case .selection: .generic
                }
            NSHapticFeedbackManager.defaultPerformer.perform(
                pattern, performanceTime: .now)
        #endif
    }
}
