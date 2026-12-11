import MaxKit
import SwiftUI

/// The problem-report card in Settings: the shake switch and the row
/// that opens the same sheet a shake does (the entry a UI test can
/// reach, since XCUITest cannot shake). Under the card, only while
/// something is stuck in the outbox, a footer says how many reports
/// wait or failed, with each failed one and why.
struct ReportSettingsCard: View {
    @Bindable var center: IOSReportCenter
    /// Opens the report sheet; the root dismisses Settings first.
    let onReportProblem: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            SettingsCard {
                shakeToggle
                SettingsDivider()
                reportRow
            }
            if let footer = reportOutboxFooter(
                counts: center.counts, failed: failedLines
            ) {
                SettingsFooter(verbatim: footer)
                    .accessibilityIdentifier("settings-report-counts")
            }
        }
        .task { await center.refresh() }
    }

    private var shakeToggle: some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            SettingsRowIcon(.vibrate)
            Toggle(isOn: $center.shakeEnabled) {
                MaxTheme.text("Shake to report a problem", style: .body)
            }
            .toggleStyle(.maxSwitch)
            .accessibilityIdentifier("settings-shake-to-report-toggle")
        }
        .settingsRowFrame()
    }

    /// Opens a modal sheet, so it has no push chevron.
    private var reportRow: some View {
        Button(action: onReportProblem) {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                SettingsRowIcon(.reportProblem)
                MaxTheme.text("Report a problem", style: .body)
                Spacer(minLength: 8)
            }
            .settingsRowFrame()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("settings-row-report-problem")
    }

    /// Each failed entry in words: when it was written, and why it is
    /// still here.
    private var failedLines: [String] {
        center.entries.compactMap { entry in
            let status: String
            switch entry.state {
            case .failed:
                status = String(localized: "Max on your Mac didn’t accept it")
            case .unreadable:
                status = String(localized: "Unreadable report file")
            case .waiting, .waitingForRepair, .needsMacUpdate, .storeFull:
                return nil
            }
            guard let createdAt = entry.createdAt else { return status }
            let date = createdAt.formatted(date: .abbreviated, time: .shortened)
            return "\(date) · \(status)"
        }
    }
}

/// The footer under the report card, or nil when the outbox is clear:
/// one line per non-zero count, then each failed entry's line.
func reportOutboxFooter(counts: ReportOutboxCounts, failed: [String]) -> String? {
    var lines: [String] = []
    if counts.waiting > 0 {
        lines.append(String(localized: "\(counts.waiting) reports waiting to send"))
    }
    if counts.failed > 0 {
        lines.append(String(localized: "\(counts.failed) reports couldn’t be sent"))
    }
    guard !lines.isEmpty else { return nil }
    return (lines + failed).joined(separator: "\n")
}
