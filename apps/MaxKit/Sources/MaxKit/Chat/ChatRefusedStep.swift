import Foundation
import SwiftUI

/// One refused step in the transcript: what Max was about to do, and
/// why it did not happen, where the step was refused.
///
/// `afterMessageID` anchors the row under the message that was last
/// when the step was refused, like an approval card, so later replies
/// stay below it. It is nil only when no message preceded the refusal.
struct ChatRefusedStep: Identifiable, Equatable, Sendable {
    let id: UUID
    /// The refused tool, so a generic title can name its action
    /// from the activity label instead of "This step" (task 806).
    let tool: String
    let refusal: StepRefusal
    let afterMessageID: UUID?
}

/// The refused rows after one more refusal. Equal adjacent rows
/// collapse into one: the engine records each distinct refusal once
/// per run, and a step refused the same way twice in a row is one
/// fact for the owner, not two rows. The same refusal under another
/// message, or after a different row, is its own row.
func addingRefusedStep(
    _ step: ChatRefusedStep, to steps: [ChatRefusedStep]
) -> [ChatRefusedStep] {
    if let last = steps.last,
        last.afterMessageID == step.afterMessageID,
        last.refusal == step.refusal
    {
        return steps
    }
    return steps + [step]
}

/// The transcript after a step was refused: the row appears immediately
/// under the last visible message, not under provisional reply text.
func refusingStep(
    _ event: StepRefusedEvent, in transcript: ChatTranscript
) -> ChatTranscript {
    var next = transcript
    let anchor = lastVisibleMessageBeforeReply(in: next)
    next.refusedSteps = addingRefusedStep(
        ChatRefusedStep(
            id: UUID(), tool: event.tool, refusal: event.refusal, afterMessageID: anchor),
        to: next.refusedSteps
    )
    return next
}

/// One refused step in the chat, drawn like a resolved approval card:
/// the surface card, the category's bare icon (the shield when the
/// refusal carries no category), the step named as its card would
/// have named it, and the reason in a quiet caption under it, where
/// a resolved card says "Denied". No buttons: there is nothing to
/// decide. See `docs/design/chat.md`, "Screens and components → Chat".
struct ChatRefusedStepRow: View {
    let step: ChatRefusedStep
    @Environment(\.locale) private var locale

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: icon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(
                    stepRefusalTitleText(step.refusal, tool: step.tool, locale: locale),
                    style: .rowTitle
                )
                MaxTheme.verbatim(
                    stepRefusalReasonText(step.refusal, locale: locale),
                    style: .caption, color: .textSecondary
                )
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .accessibilityElement(children: .combine)
        .accessibilityLabel(
            Text(verbatim: stepRefusalLineText(step.refusal, tool: step.tool, locale: locale))
        )
        .accessibilityIdentifier("chat-step-refused")
    }

    private var icon: MaxIcon {
        step.refusal.categories.first.map(approvalCategoryIcon) ?? .shieldCheck
    }
}
