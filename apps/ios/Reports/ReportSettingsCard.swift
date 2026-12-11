import MaxKit
import SwiftUI

/// The problem-report card in Settings: the shake toggle, the row
/// that opens the same sheet a shake does (the entry a UI test can
/// reach, since XCUITest cannot shake), and the outbox counts with
/// the failed entries and their status.
struct ReportSettingsCard: View {
    @Bindable var center: IOSReportCenter
    /// Opens the report sheet; the root dismisses Settings first.
    let onReportProblem: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            shakeToggle
            RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
            reportRow
            RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
            countsLine
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .task { await center.refresh() }
    }

    private var shakeToggle: some View {
        HStack(spacing: 12) {
            icon(.alert)
            Toggle(isOn: $center.shakeEnabled) {
                MaxTheme.text("Shake to report a problem", style: .body)
            }
            .tint(MaxTheme.ColorToken.textPrimary.color)
            .accessibilityIdentifier("settings-shake-to-report-toggle")
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    private var reportRow: some View {
        Button(action: onReportProblem) {
            HStack(spacing: 12) {
                icon(.alert)
                MaxTheme.text("Report a problem", style: .body)
                Spacer(minLength: 8)
                MaxIcon.disclosure.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("settings-row-report-problem")
    }

    /// The waiting and failed counts, and each failed entry with
    /// its status, so a report that cannot leave is visible here
    /// instead of only in the outbox folder.
    private var countsLine: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(
                countsText, style: .caption, color: .textSecondary
            )
            .accessibilityIdentifier("settings-report-counts")
            ForEach(failedEntries, id: \.id) { entry in
                MaxTheme.verbatim(
                    failedText(entry), style: .caption, color: .destructive
                )
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 12)
    }

    private var countsText: String {
        String(
            localized: "Waiting to send: \(center.counts.waiting) · Failed: \(center.counts.failed)"
        )
    }

    /// The entries the failed count counts: failed and unreadable.
    private var failedEntries: [ReportOutboxEntrySummary] {
        center.entries.filter { entry in
            switch entry.state {
            case .failed, .unreadable: return true
            case .waiting, .waitingForRepair, .needsMacUpdate, .storeFull:
                return false
            }
        }
    }

    /// One failed entry in words: when it was written, and why it
    /// is still here.
    private func failedText(_ entry: ReportOutboxEntrySummary) -> String {
        let status: String
        switch entry.state {
        case .failed(let code):
            status = String(localized: "Failed (HTTP \(code))")
        case .unreadable:
            status = String(localized: "Unreadable report file")
        case .waiting, .waitingForRepair, .needsMacUpdate, .storeFull:
            status = String(localized: "Waiting to send")
        }
        guard let createdAt = entry.createdAt else { return status }
        let date = createdAt.formatted(date: .abbreviated, time: .shortened)
        return "\(date) · \(status)"
    }

    private func icon(_ icon: MaxIcon) -> some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(
                width: MaxTheme.Spacing.rowIconSize,
                height: MaxTheme.Spacing.rowIconSize
            )
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
            .accessibilityHidden(true)
    }
}
