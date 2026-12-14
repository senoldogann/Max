import SwiftUI

/// The same owner-facing run detail on Mac and iPhone. The feed doesn't
/// fetch a timeline until a row opens, and a step's detail is already local.
struct ActivityDetailSheet: View {
    let item: ActivityItem
    let session: ActivitySession
    let onOpenConversation: () -> Void
    let onOpenApproval: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @Environment(\.locale) private var locale
    @State private var snapshot: ActivityRunSteps?
    @State private var failed = false
    @State private var unavailable = false
    @State private var loading = false

    private var state: ActivityState { snapshot?.state ?? item.state }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                    summary
                    timeline
                    if state == .waiting, let approval = item.approvalID {
                        Button { onOpenApproval(approval) } label: {
                            Text(localized("Open approval"))
                        }
                        .accessibilityIdentifier("activity-detail-approval")
                    }
                    Button(action: onOpenConversation) {
                        Text(localized("Open conversation"))
                    }
                    .accessibilityIdentifier("activity-detail-conversation")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(MaxTheme.Spacing.screenMargin)
                .readableColumn()
            }
            .background(MaxTheme.ColorToken.background.color)
            .navigationTitle(Text(localized("Run details")))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Text(localized("Close")) }
                }
            }
            .refreshable { await load() }
            .accessibilityIdentifier("activity-detail")
        }
        .task(id: item.id) { await load() }
        .presentationDetents([.large])
        #if os(macOS)
            .frame(width: 480, height: 600)
        #endif
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim(activityTitleText(for: item, locale: locale), style: .sheetTitle)
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: 6) {
                Circle()
                    .fill(statusColor.color)
                    .frame(width: 7, height: 7)
                    .accessibilityHidden(true)
                MaxTheme.text(statusTitle, style: .rowSubtitle)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .accessibilityIdentifier("activity-detail-status")
            MaxTheme.text(narrative, style: .rowSubtitle)
            if let step = snapshot?.steps.last {
                Text("Latest recorded step:", bundle: .module)
                    .font(.subheadline)
                    + Text(verbatim: " ")
                    + Text(step.kind.title).font(.subheadline)
            }
        }
    }

    @ViewBuilder
    private var timeline: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(localized("Steps"), style: .rowTitle)
                .accessibilityAddTraits(.isHeader)
            if let snapshot {
                if snapshot.truncated {
                    MaxTheme.text(localized("Showing the most recent steps."), style: .caption)
                }
                if snapshot.steps.isEmpty {
                    MaxTheme.text(localized("No steps were recorded for this run."), style: .rowSubtitle)
                } else {
                    stepRows(snapshot.steps)
                }
            } else if unavailable {
                MaxTheme.text(localized("Steps aren’t available for this run."), style: .rowSubtitle)
            } else if !failed {
                ProgressView()
            }
            if failed {
                MaxTheme.text(localized("Steps couldn’t be loaded."), style: .rowSubtitle)
                Button { Task { await load() } } label: { Text(localized("Try again")) }
                    .disabled(loading)
            }
        }
        .accessibilityIdentifier("activity-detail-timeline")
    }

    private func stepRows(_ steps: [ActivityRunStep]) -> some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            ForEach(steps) { step in
                NavigationLink {
                    stepDetail(step)
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: "circle.fill")
                            .font(.system(size: 7))
                            .foregroundStyle(MaxTheme.ColorToken.statusBlue.color)
                            .accessibilityHidden(true)
                        MaxTheme.text(step.kind.title, style: .rowSubtitle)
                        Spacer(minLength: 8)
                        MaxTheme.verbatim(stepTime(step), style: .caption)
                        Image(systemName: "chevron.forward")
                            .font(.caption)
                            .accessibilityHidden(true)
                    }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("activity-step")
            }
        }
    }

    private func stepDetail(_ step: ActivityRunStep) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                MaxTheme.text(step.kind.title, style: .sheetTitle)
                    .accessibilityAddTraits(.isHeader)
                MaxTheme.verbatim(stepTime(step), style: .caption)
                MaxTheme.text(step.kind.explanation, style: .rowSubtitle)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .navigationTitle(Text(localized("Step details")))
        .accessibilityIdentifier("activity-step-detail")
    }

    private func stepTime(_ step: ActivityRunStep) -> String {
        activityRowTimeText(step.time, calendar: .current, locale: locale)
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        failed = false
        defer { loading = false }
        do {
            let loaded = try await session.runSteps(id: item.id)
            guard !Task.isCancelled else { return }
            snapshot = loaded
            unavailable = loaded == nil
        } catch {
            failed = !Task.isCancelled
        }
    }

    private var statusTitle: LocalizedStringResource {
        switch state {
        case .finished: localized("Finished")
        case .waiting: localized("Waiting for your approval")
        case .failed: localized("Failed")
        case .interrupted: localized("Interrupted")
        case .unknown("running"): localized("In progress")
        case .unknown: localized("Status unavailable")
        }
    }

    private var statusColor: MaxTheme.ColorToken {
        switch state {
        case .finished: .statusGreen
        case .failed, .interrupted: .destructive
        case .waiting, .unknown("running"): .statusBlue
        case .unknown: .textSecondary
        }
    }

    private var narrative: LocalizedStringResource {
        switch state {
        case .finished: localized("Max finished this run.")
        case .waiting: localized("Max paused this run for your approval.")
        case .failed: localized("Max couldn’t finish this run.")
        case .interrupted: localized("This run was interrupted before it finished.")
        case .unknown("running"): localized("Max hasn’t finished this run yet.")
        case .unknown: localized("This version of Max doesn’t recognize the run’s status.")
        }
    }
}

private extension ActivityRunStepKind {
    var title: LocalizedStringResource {
        switch self {
        case .webSearch: localized("Web search requested")
        case .browserNavigation: localized("Page requested")
        case .browserAction: localized("Browser action requested")
        case .macAction: localized("Mac action requested")
        case .memorySearch: localized("Memory search requested")
        case .memoryEdit: localized("Memory edit requested")
        case .approvalRequested: localized("Approval requested")
        case .approvalResolved: localized("Approval resolved")
        case .unknown: localized("Unrecognized step")
        }
    }

    var explanation: LocalizedStringResource {
        switch self {
        case .webSearch, .browserNavigation, .browserAction, .macAction, .memorySearch, .memoryEdit:
            localized("This records what Max requested, not whether it succeeded.")
        case .approvalRequested:
            localized("Max asked for a decision before proceeding.")
        case .approvalResolved:
            localized("The approval was no longer pending after this step.")
        case .unknown:
            localized("This version of Max doesn’t recognize the step’s kind.")
        }
    }
}
