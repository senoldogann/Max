import MaxKit
import SwiftUI

/// The report sheet for one presentation, wherever it opens from:
/// the root after pairing, or the pairing screen before it. Send
/// queues through the center; the sheet dismisses itself when that
/// returns. It wears the Settings header, titled like the row that
/// opens it, with the close circle on the right.
struct IOSReportSheetView: View {
    let center: IOSReportCenter
    let presentation: IOSReportPresentation

    var body: some View {
        ReportSheet(
            screenshotJPEG: presentation.screenshotJPEG,
            includeScreenshotInitially: presentation.includeScreenshotInitially,
            onSend: { note, screenshot in
                try await center.send(
                    note: note, screenshotJPEG: screenshot,
                    presentation: presentation
                )
            }
        )
        .settingsHeader(
            title: String(localized: "Report a problem"),
            buttonIcon: .close,
            buttonLabel: String(localized: "Close"),
            buttonEdge: .trailing
        )
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
    }
}
