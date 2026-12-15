import Foundation
import SwiftUI

struct ChatRecoveryStep: Equatable, Sendable {
    let callID: String
    let channel: String
    let failed: Bool
    let afterMessageID: UUID

    var id: String { "\(afterMessageID.uuidString):\(callID)" }

    var channelLabel: String.LocalizationValue {
        switch channel {
        case "web_read": "Reading a page"
        case "web_search": "Searching the web"
        case "browser": "Using the browser"
        case "desktop": "Checking an app on the Mac"
        case "calendar": "Checking the calendar"
        default: "Trying another route"
        }
    }
}

func addingRecoveryStep(_ step: ChatRecoveryStep, to steps: [ChatRecoveryStep]) -> [ChatRecoveryStep] {
    guard !steps.contains(where: { $0.id == step.id }) else { return steps }
    return Array((steps + [step]).suffix(18))
}

/// One quiet line shared by iPhone and the Mac reading column.
struct ChatRecoveryRow: View {
    let step: ChatRecoveryStep
    let locale: Locale

    var body: some View {
        let label = String(localized: step.channelLabel, table: "Chat", bundle: .module, locale: locale)
        let result = step.failed
            ? String(localized: "Failed", table: "Shared", bundle: .module, locale: locale)
            : String(localized: "Done", table: "Shared", bundle: .module, locale: locale)
        HStack(spacing: 7) {
            (step.failed ? MaxIcon.alert : .check).view(size: 13)
                .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                .accessibilityHidden(true)
            Text(verbatim: label)
            Text(verbatim: "·")
                .accessibilityHidden(true)
            Text(verbatim: result)
        }
        .font(MaxTheme.TextStyle.caption.font)
        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
        .padding(.vertical, 3)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("chat-recovery-\(step.failed ? "failed" : "done")")
    }
}
