#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

enum ChatHaptic: Equatable {
    case approvalAllowed, approvalDenied, replyFinished, pushToTalkStarted, pushToTalkEnded
}

@MainActor
func playHaptic(_ event: ChatHaptic) {
    #if os(iOS)
    switch event {
    case .approvalAllowed, .replyFinished:
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    case .approvalDenied:
        UINotificationFeedbackGenerator().notificationOccurred(.warning)
    case .pushToTalkStarted, .pushToTalkEnded:
        UISelectionFeedbackGenerator().selectionChanged()
    }
    #elseif os(macOS)
    let pattern: NSHapticFeedbackManager.FeedbackPattern = switch event {
    case .approvalAllowed, .replyFinished: .alignment
    case .approvalDenied: .levelChange
    case .pushToTalkStarted, .pushToTalkEnded: .generic
    }
    NSHapticFeedbackManager.defaultPerformer.perform(pattern, performanceTime: .now)
    #endif
}
