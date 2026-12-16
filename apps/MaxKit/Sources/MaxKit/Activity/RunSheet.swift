import SwiftUI

/// The run sheet (task 539): status chip, title, outcome, time,
/// narrative, then the steps grouped MAIN and SUBAGENT 01... Tapping a
/// step opens its detail: a readable account, never raw arguments,
/// secrets or page text.
struct RunSheet: View {
    let item: ActivityItem
    let session: ActivitySession
    let onOpenConversation: (String) -> Void

    @State private var steps: RunSteps?
    @State private var selectedStep: ToolStep?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                header
                if let narrative = activityNarrativeText(for: item, locale: .current),
                    !narrative.isEmpty
                {
                    MarkdownBlocksView(content: narrative, headingScale: .bubble)
                }
                stepGroups
                Button {
                    dismiss()
                    onOpenConversation(item.conversationID)
                } label: {
                    Text(localized("Open conversation", table: "ActivityActions"))
                }
                .maxPointerCursor()
                .accessibilityIdentifier("run-sheet-open-conversation")
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .opensLinksInApp()
        .accessibilityIdentifier("run-sheet")
        .task {
            steps = await session.loadSteps(runID: item.id)
        }
        .sheet(item: $selectedStep) { step in
            RunStepDetail(step: step)
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: runStatusText(for: item, locale: .current))
                .font(.caption.weight(.semibold))
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color, in: Capsule()
                )
                .accessibilityIdentifier("run-sheet-status")
            MaxTheme.verbatim(
                activityTitleText(for: item, locale: .current), style: .sheetTitle
            )
            .accessibilityAddTraits(.isHeader)
            if let outcome = activityOutcomeText(for: item, locale: .current).map(markdownPreview),
                !outcome.isEmpty
            {
                MaxTheme.verbatim(outcome, style: .rowSubtitle)
            }
            if let refusal = activityRefusalText(for: item, locale: .current) {
                // The last refused step (task 387), as the row shows it.
                MaxTheme.verbatim(refusal, style: .caption, color: .textSecondary)
            }
            MaxTheme.verbatim(
                activityRowTimeText(item.time, calendar: .current, locale: .current),
                style: .caption
            )
        }
    }

    @ViewBuilder
    private var stepGroups: some View {
        if let steps {
            ForEach(steps.groups) { group in
                VStack(alignment: .leading, spacing: 8) {
                    MaxTheme.verbatim(runStepGroupTitle(agent: group.agent), style: .sectionHeader)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(group.steps, id: \.callID) { step in
                        Button {
                            selectedStep = step
                        } label: {
                            stepRow(step)
                        }
                        .buttonStyle(.plain)
                        .maxPointerCursor()
                        .accessibilityIdentifier("run-step-row")
                        .accessibilityHint(Text(localized("Opens step details", table: "ActivityActions")))
                    }
                }
            }
        }
    }

    private func stepRow(_ step: ToolStep) -> some View {
        let title = runStepTitleText(for: step, locale: .current)
        let result = runStepResultText(for: step, locale: .current)
        return HStack(alignment: .top, spacing: 10) {
            Image(systemName: stepSymbol(step))
                .foregroundStyle(stepTint(step))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(title, style: .rowTitle)
                if !result.isEmpty {
                    MaxTheme.verbatim(result, style: .rowSubtitle)
                }
            }
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: result.isEmpty ? title : "\(title), \(result)"))
    }
}

/// One step's detail: what it did and how it ended, in words, with the
/// target and timing where recorded. Nothing raw rides along.
private struct RunStepDetail: View {
    let step: ToolStep

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.verbatim(
                    runStepTitleText(for: step, locale: .current), style: .sheetTitle
                )
                .accessibilityAddTraits(.isHeader)
                let result = runStepResultText(for: step, locale: .current)
                if !result.isEmpty {
                    MaxTheme.verbatim(result, style: .body)
                }
                if let target = step.target, !target.isEmpty {
                    detailLine(label: localized("Target", table: "ActivityActions"), value: target)
                }
                if let durationMs = step.durationMs {
                    detailLine(
                        label: localized("Duration", table: "ActivityActions"),
                        value: String(
                            localized: LocalizedStringResource(
                                "\(durationMs) ms", table: "ActivityActions", bundle: .module
                            )
                        )
                    )
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("run-step-detail")
    }

    private func detailLine(label: LocalizedStringResource, value: String) -> some View {
        HStack(spacing: 8) {
            Text(label).font(.caption.weight(.semibold))
            MaxTheme.verbatim(value, style: .caption)
        }
        .accessibilityElement(children: .combine)
    }
}

private func stepSymbol(_ step: ToolStep) -> String {
    switch step.outcome {
    case .ok: return "checkmark.circle.fill"
    case .failed, .denied: return "xmark.circle.fill"
    case .timedOut, .stopped: return "minus.circle.fill"
    case .notSeen, .unknown: return "circle"
    }
}

private func stepTint(_ step: ToolStep) -> Color {
    switch step.outcome {
    case .ok: return MaxTheme.ColorToken.statusGreen.color
    case .failed, .denied: return MaxTheme.ColorToken.destructive.color
    case .timedOut, .stopped, .notSeen, .unknown:
        return MaxTheme.ColorToken.textSecondary.color
    }
}

extension ToolStep: Identifiable {
    public var id: String { callID }
}
