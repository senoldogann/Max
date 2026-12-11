import SwiftUI
import MaxKit

/// The label of the button that accepts an idea: a chat idea starts a
/// chat, a schedule idea adds a schedule that waits paused for review, and
/// a kind this build does not know starts whatever the engine creates.
func ideaAcceptTitle(_ kind: IdeaKind) -> LocalizedStringResource {
    switch kind {
    case .chat: return "Start"
    case .schedule: return "Add schedule"
    case .unknown: return "Start"
    }
}

/// One idea, opened from its row: the tile, the whole title and why, for a
/// schedule idea a note that it is saved paused, and two equal capsules, "Hide" and the
/// accept action. The sheet stays open while the action runs and shows why
/// it failed; it closes once the idea is accepted or hidden.
struct IdeaSheet: View {

    private enum Action {
        case accept
        case hide
    }

    let idea: Idea
    let session: IdeasSession
    let onAccepted: (AcceptedIdea) -> Void
    let onHidden: () -> Void

    @State private var running: Action?
    @State private var failure: String?

    var body: some View {
        ScrollView {
            details
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 28)
        }
        .scrollBounceBehavior(.basedOnSize)
        .safeAreaInset(edge: .bottom) {
            buttons
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 12)
                .padding(.bottom, 8)
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(MaxTheme.Radius.sheet)
        .presentationBackground(MaxTheme.ColorToken.surface.color)
    }

    private var details: some View {
        let row = ideaRowModel(idea)
        return VStack(alignment: .leading, spacing: 0) {
            RowTile(icon: row.icon, tint: row.tint)
            MaxTheme.verbatim(idea.title, style: .profileName)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 16)
            MaxTheme.verbatim(idea.why, style: .body, color: .textSecondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
            if idea.kind == .schedule {
                scheduleNote
                    .padding(.top, 16)
            }
            if let failure {
                failureLine(failure)
                    .padding(.top, 16)
            }
        }
    }

    /// That a schedule idea becomes a paused schedule to review first. The
    /// idea's cron is in UTC, so its time is not shown here as if it were
    /// local; Schedules shows the saved schedule.
    private var scheduleNote: some View {
        HStack(alignment: .top, spacing: 8) {
            MaxIcon.clockThree.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.text(
                "It’s saved paused, so you can review it before it runs.", style: .caption
            )
            .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }

    private func failureLine(_ failure: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(failure, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            Button(action: hide) {
                label("Hide", isRunning: running == .hide)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            Button(action: accept) {
                label(ideaAcceptTitle(idea.kind), isRunning: running == .accept)
            }
            .buttonStyle(MaxPrimaryCapsuleStyle())
        }
        .disabled(running != nil || session.actingIdeaID != nil)
    }

    private func label(_ title: LocalizedStringResource, isRunning: Bool) -> some View {
        ZStack {
            Text(title).opacity(isRunning ? 0 : 1)
            if isRunning {
                ProgressView().controlSize(.small)
            }
        }
        .frame(maxWidth: .infinity)
    }

    private func accept() {
        running = .accept
        failure = nil
        Task {
            let accepted = await session.accept(idea)
            running = nil
            if let accepted {
                onAccepted(accepted)
            } else {
                failure = session.actionFailure
            }
        }
    }

    private func hide() {
        running = .hide
        failure = nil
        Task {
            let hidden = await session.dismiss(idea)
            running = nil
            if hidden {
                onHidden()
            } else {
                failure = session.actionFailure
            }
        }
    }
}
