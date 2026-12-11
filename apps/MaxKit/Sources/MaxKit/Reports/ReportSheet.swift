import SwiftUI

#if os(macOS)
    import AppKit
#else
    import UIKit
#endif

/// The shared problem-report sheet: a required note, what gets
/// attached, and the screenshot the caller captured.
///
/// The caller owns capture and delivery: it passes the screenshot
/// JPEG (or nil) and whether it starts included — on by default, and
/// off when the Live browser or desktop view is on screen, which only
/// the caller can know. `onSend` receives the trimmed note and the
/// screenshot to attach, or nil when the owner turned it off or
/// removed it; the sheet dismisses when `onSend` returns, and stays
/// with the note intact when it throws.
public struct ReportSheet: View {
    private let onSend: (String, Data?) async throws -> Void
    private let onCancel: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var note: String
    @State private var screenshot: Data?
    @State private var includeScreenshot: Bool
    @State private var showsAttachments: Bool
    @State private var isSending: Bool
    @State private var failure: String?

    public init(
        screenshotJPEG: Data?,
        includeScreenshotInitially: Bool,
        onSend: @escaping (String, Data?) async throws -> Void,
        onCancel: @escaping () -> Void
    ) {
        self.onSend = onSend
        self.onCancel = onCancel
        _note = State(initialValue: "")
        _screenshot = State(initialValue: screenshotJPEG)
        _includeScreenshot = State(
            initialValue: includeScreenshotInitially && screenshotJPEG != nil
        )
        _showsAttachments = State(initialValue: true)
        _isSending = State(initialValue: false)
        _failure = State(initialValue: nil)
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            header
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    noteField
                    attachmentsDisclosure
                    screenshotRow
                    if let failure {
                        failureText(failure)
                    }
                }
            }
            buttons
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(minWidth: 320, maxWidth: 560, minHeight: 420)
        .background(MaxTheme.ColorToken.background.color)
    }

    private var header: some View {
        HStack(spacing: 8) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 24, height: 24)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            MaxTheme.text(localized("Report a problem"), style: .sheetTitle)
            Spacer()
        }
    }

    private var noteField: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(localized("What went wrong?"), style: .caption)
            ZStack(alignment: .topLeading) {
                if note.isEmpty {
                    MaxTheme.text(
                        localized("Describe the problem"), style: .body,
                        color: .textTertiary
                    )
                    .padding(.horizontal, 12)
                    .padding(.vertical, 10)
                }
                TextEditor(text: $note)
                    .font(MaxTheme.TextStyle.body.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .scrollContentBackground(.hidden)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .frame(minHeight: 120)
                    .accessibilityLabel(Text(localized("What went wrong?")))
                    .accessibilityIdentifier("report-note-field")
            }
            .background(MaxTheme.ColorToken.surface.color)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card))
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
                    .stroke(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            if trimmedNote.unicodeScalars.count > 4000 {
                MaxTheme.text(
                    localized("Keep the note to 4000 characters or fewer."),
                    style: .caption, color: .destructive
                )
            } else {
                MaxTheme.verbatim("\(trimmedNote.unicodeScalars.count) / 4000", style: .caption)
            }
        }
    }

    /// What a report carries, in plain words, including where the
    /// contents go after they reach the Mac. It starts open: the
    /// owner reads it before sending, not after tapping to reveal it.
    private var attachmentsDisclosure: some View {
        VStack(alignment: .leading, spacing: 8) {
            Button {
                showsAttachments.toggle()
            } label: {
                HStack(spacing: 8) {
                    MaxTheme.text(localized("What gets attached"), style: .body)
                    Spacer()
                    MaxIcon.disclosure.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .rotationEffect(.degrees(showsAttachments ? 90 : 0))
                }
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if showsAttachments {
                MaxTheme.text(
                    localized(
                        "Your note, the screen name, app and device details, recent diagnostic events and, if included, the screenshot are attached. Reports stay on your Mac, but the AI lead that reads them sends their contents to its model provider."
                    ),
                    style: .rowSubtitle
                )
            }
        }
    }

    @ViewBuilder
    private var screenshotRow: some View {
        if let screenshot {
            HStack(spacing: 12) {
                thumbnail(screenshot)
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.text(localized("Screenshot"), style: .body)
                    Toggle(isOn: $includeScreenshot) {
                        MaxTheme.text(localized("Include screenshot"), style: .caption)
                    }
                    .tint(MaxTheme.ColorToken.textPrimary.color)
                }
                Spacer()
                Button {
                    self.screenshot = nil
                    includeScreenshot = false
                } label: {
                    MaxIcon.close.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 20, height: 20)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .frame(
                            width: MaxTheme.Spacing.minTouchTarget,
                            height: MaxTheme.Spacing.minTouchTarget
                        )
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Remove screenshot")))
            }
            .padding(12)
            .background(MaxTheme.ColorToken.surface.color)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card))
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
                    .stroke(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
        }
    }

    @ViewBuilder
    private func thumbnail(_ data: Data) -> some View {
        if let image = platformImage(data) {
            image
                .resizable()
                .scaledToFit()
                .frame(width: 72, height: 72)
                .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card))
                .opacity(includeScreenshot ? 1 : 0.4)
                .accessibilityHidden(true)
        }
    }

    private func platformImage(_ data: Data) -> Image? {
        #if os(macOS)
            return NSImage(data: data).map { Image(nsImage: $0) }
        #else
            return UIImage(data: data).map { Image(uiImage: $0) }
        #endif
    }

    private func failureText(_ failure: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(
                localized("The report could not be saved. Try again."),
                style: .caption, color: .destructive
            )
            MaxTheme.verbatim(failure, style: .caption, color: .destructive)
                .textSelection(.enabled)
        }
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            Button {
                onCancel()
                dismiss()
            } label: {
                MaxTheme.text(localized("Cancel"), style: .body)
                    .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                    .background(MaxTheme.ColorToken.surface.color)
                    .clipShape(Capsule())
                    .overlay {
                        Capsule().stroke(
                            MaxTheme.ColorToken.separator.color, lineWidth: 1
                        )
                    }
            }
            .buttonStyle(.plain)
            .disabled(isSending)
            Button {
                send()
            } label: {
                MaxTheme.text(
                    localized("Send"), style: .body, color: .background
                )
                .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                .background(MaxTheme.ColorToken.textPrimary.color)
                .clipShape(Capsule())
                .opacity(canSend ? 1 : 0.4)
            }
            .buttonStyle(.plain)
            .disabled(!canSend)
            .accessibilityIdentifier("report-send-button")
        }
    }

    private var trimmedNote: String {
        note.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var canSend: Bool {
        !isSending && (1...4000).contains(trimmedNote.unicodeScalars.count)
    }

    private func send() {
        isSending = true
        failure = nil
        let attached = includeScreenshot ? screenshot : nil
        Task {
            do {
                try await onSend(trimmedNote, attached)
                dismiss()
            } catch {
                failure = error.localizedDescription
                isSending = false
            }
        }
    }
}
