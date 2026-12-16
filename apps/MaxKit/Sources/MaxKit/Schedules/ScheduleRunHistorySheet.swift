import SwiftUI

/// One schedule's runs, newest first, from `GET /v1/schedules/{id}/runs`
/// (task 541). The editor opens it on both iPhone and Mac; the rows are
/// the pure status and time words from `ScheduleRuns.swift`.
struct ScheduleRunHistorySheet: View {
    let session: SchedulesSession
    let schedule: Schedule

    @Environment(\.dismiss) private var dismiss
    @State private var runs: [ScheduleRun] = []
    @State private var failure: String?
    @State private var loading = true

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if loading && runs.isEmpty {
                        ProgressView()
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.top, MaxTheme.Spacing.sectionGap)
                            .accessibilityLabel(
                                Text(localized("Loading run history", table: "Schedules"))
                            )
                    } else if let failure, runs.isEmpty {
                        MaxInlineError(message: failure, action: retry)
                    } else if runs.isEmpty {
                        MaxTheme.text(localized("No runs yet.", table: "Schedules"), style: .rowSubtitle)
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.top, MaxTheme.Spacing.sectionGap)
                            .accessibilityIdentifier("schedule-run-history-empty")
                    } else {
                        if let failure {
                            MaxInlineError(message: failure, action: retry)
                        }
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(Array(runs.enumerated()), id: \.element.id) { index, run in
                                row(run)
                                if index < runs.count - 1 {
                                    ScheduleFormDivider()
                                }
                            }
                        }
                        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                        .background(
                            MaxTheme.ColorToken.groupedSurface.color,
                            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                        )
                        .accessibilityIdentifier("schedule-run-history-list")
                    }
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.vertical, 12)
            }
            .refreshable { await load() }
            .background(MaxTheme.ColorToken.groupedBackground.color)
            .navigationTitle(localized("Run history", table: "Schedules"))
            #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button {
                        dismiss()
                    } label: {
                        Text("Done", tableName: "Shared", bundle: .module)
                    }
                    .accessibilityIdentifier("schedule-run-history-done")
                }
            }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
        .presentationDetents([.large])
        .task { await load() }
        #if os(macOS)
            .frame(width: 480, height: 560)
        #endif
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: loading) {
            Task { await load() }
        }
    }

    private func row(_ run: ScheduleRun) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Circle()
                .fill(
                    run.status == "error"
                        ? MaxTheme.ColorToken.destructive.color
                        : MaxTheme.ColorToken.textSecondary.color
                )
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
            MaxTheme.verbatim(scheduleRunStatusText(run), style: .rowTitle)
            Spacer(minLength: 8)
            MaxTheme.verbatim(
                scheduleRunTimeText(run, calendar: .current, locale: .current), style: .caption
            )
        }
        .frame(minHeight: 44)
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("schedule-run-history-row")
    }

    private func load() async {
        loading = true
        do {
            runs = try await session.runs(schedule)
            failure = nil
        } catch is CancellationError {
            return
        } catch {
            failure = scheduleErrorMessage(for: error)
        }
        loading = false
    }
}
