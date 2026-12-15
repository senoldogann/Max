import CoreTransferable
import SwiftUI
import UniformTypeIdentifiers

/// Prepare first. Only the owner's separate Save or Share action exports bytes.
@MainActor
public struct DiagnosticsExportSheet: View {
    private let reportID: UUID?
    private let onClose: (() -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var session: DiagnosticsExportSession?
    @State private var document: PrivacyArchiveDocument?
    @State private var showsSave = false
    @State private var saveFailed = false

    public init(client: MaxClient?, reportID: UUID? = nil, onClose: (() -> Void)? = nil) {
        self.reportID = reportID
        self.onClose = onClose
        _session = State(initialValue: client.map { DiagnosticsExportSession(client: $0) })
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    MaxTheme.text(localized("Export diagnostics"), style: .sheetTitle)
                        .accessibilityAddTraits(.isHeader)
                    Spacer()
                    Button {
                        if let onClose { onClose() } else { dismiss() }
                    } label: { Text(localized("Close")) }
                        .accessibilityIdentifier("diagnostics-close")
                }
                Text(localized("This package excludes messages, report notes and screenshots."))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Text(localized("Your Mac needs to be reachable to prepare the package."))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if let session { actions(session) }
                if saveFailed {
                    MaxTheme.text(localized("The diagnostic package could not be saved."), style: .caption)
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: 480, alignment: .leading)
        }
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .fileExporter(
            isPresented: $showsSave, document: document, contentType: .zip,
            defaultFilename: "max-diagnostics"
        ) { result in
            document = nil
            if case .failure = result { saveFailed = true }
        }
        .onChange(of: showsSave) { _, isShowing in
            if !isShowing { document = nil }
        }
        .onDisappear {
            session?.clear()
            document = nil
        }
        .accessibilityIdentifier("diagnostics-export-sheet")
    }

    @ViewBuilder
    private func actions(_ session: DiagnosticsExportSession) -> some View {
        switch session.state {
        case .preparing:
            ProgressView().accessibilityLabel(Text(localized("Prepare diagnostics")))
        case .ready(let archive):
            HStack(spacing: 12) {
                Button {
                    saveFailed = false
                    document = PrivacyArchiveDocument(data: archive)
                    showsSave = true
                } label: { Text(localized("Save")) }
                    .accessibilityIdentifier("diagnostics-save")
                ShareLink(
                    item: DiagnosticShareArchive(bytes: archive),
                    preview: SharePreview(Text(localized("Export diagnostics")))
                ) {
                    Text(localized("Share"))
                }
                .accessibilityIdentifier("diagnostics-share")
            }
            .buttonStyle(.bordered)
        case .idle:
            prepare(session)
        case .failed(let reason):
            if let message = failureMessage(reason) {
                Text(message).foregroundStyle(.secondary)
                    .accessibilityIdentifier("diagnostics-error")
            }
            prepare(session)
        }
    }

    private func prepare(_ session: DiagnosticsExportSession) -> some View {
        Button {
            Task { await session.prepare(reportID: reportID) }
        } label: { Text(localized("Prepare diagnostics")) }
            .buttonStyle(.borderedProminent)
            .accessibilityIdentifier("diagnostics-prepare")
    }

    private func failureMessage(_ failure: DiagnosticsExportSession.Failure) -> LocalizedStringResource? {
        switch failure {
        case .needsEngine: nil // The reachability sentence is always visible.
        case .updateRequired: localized("Update Max to export diagnostics.")
        case .reportUnavailable: localized("This report is not available on this device.")
        case .alreadyPreparing: localized("Another diagnostic package is being prepared.")
        case .tooLarge: localized("The diagnostic package is too large.")
        case .unavailable: localized("The diagnostic package could not be prepared.")
        }
    }
}

private struct DiagnosticShareArchive: Transferable {
    let bytes: Data

    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(exportedContentType: .zip) { (archive: Self) in archive.bytes }
            .suggestedFileName("max-diagnostics.zip")
    }
}
