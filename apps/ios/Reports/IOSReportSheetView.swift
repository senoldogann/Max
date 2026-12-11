import MaxKit
import SwiftUI

/// The report sheet for one presentation, wherever it opens from:
/// the root after pairing, or the pairing screen before it. Send
/// queues through the center; the sheet dismisses itself when that
/// returns.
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
            },
            onCancel: {}
        )
        .presentationDetents([.large])
    }
}

