import MaxKit
import SwiftUI

/// The Reports pane in Mac Settings, a grouped form like the other
/// panes: how many reports wait or could not be sent, each entry that
/// needs the owner's eye with its status, and the button that opens
/// the same report window the Help menu does.
struct MacReportsPane: View {
    let center: MacReportCenter
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Form {
            Section {
                LabeledContent("Waiting to send") {
                    Text(verbatim: "\(center.counts.waiting)")
                }
                LabeledContent("Couldn’t be sent") {
                    Text(verbatim: "\(center.counts.failed)")
                }
                ForEach(attentionRows, id: \.id) { row in
                    LabeledContent {
                        Text(verbatim: row.status)
                            .foregroundStyle(row.isFailure
                                ? MaxTheme.ColorToken.destructiveText.color
                                : MaxTheme.ColorToken.textSecondary.color)
                    } label: {
                        Text(verbatim: row.date)
                    }
                }
            } footer: {
                MaxTheme.text(
                    "Reports are saved on this Mac and sent to Max as soon as it can take them.",
                    style: .caption
                )
            }
            .accessibilityIdentifier("settings-report-counts")
            Section {
                HStack {
                    Spacer()
                    Button("Report a Problem…") {
                        openWindow.openReport(center: center)
                    }
                    .maxPointerCursor()
                    .accessibilityIdentifier("settings-row-report-problem")
                }
            }
        }
        .formStyle(.grouped)
        .task { await center.refresh() }
    }

    private var attentionRows: [MacReportAttentionRow] {
        center.entries.compactMap(macReportAttentionRow)
    }
}

/// One outbox entry as the Reports pane lists it.
struct MacReportAttentionRow {
    let id: UUID
    let date: String
    let status: String
    let isFailure: Bool
}

/// The row for one entry that will not clear on its own, or nil for
/// one that is simply waiting. A 426 and a missing report intake both
/// land in `needsMacUpdate`: the entry stays queued and goes once the
/// API versions match again, so it reads as an update to make, not a
/// failure. A failure shows no HTTP code, as on the iPhone.
func macReportAttentionRow(_ entry: ReportOutboxEntrySummary) -> MacReportAttentionRow? {
    let status: String
    let isFailure: Bool
    switch entry.state {
    case .waiting:
        return nil
    case .waitingForRepair, .storeFull:
        status = String(localized: "Waiting to send")
        isFailure = false
    case .needsMacUpdate:
        status = String(localized: "Update this app")
        isFailure = false
    case .failed:
        status = String(localized: "Max didn’t accept it")
        isFailure = true
    case .unreadable:
        status = String(localized: "Unreadable report file")
        isFailure = true
    }
    let date = entry.createdAt?.formatted(date: .abbreviated, time: .shortened)
        ?? String(localized: "Unknown date")
    return MacReportAttentionRow(id: entry.id, date: date, status: status, isFailure: isFailure)
}
