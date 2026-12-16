import SwiftUI

#if os(macOS)
    import AppKit
#else
    import UIKit
#endif

/// The shared problem-report sheet: a required note, the screenshot the
/// caller captured, what gets attached, and Send.
///
/// The sheet is a grouped settings page without its own header: the caller
/// pins the title and the close circle above it (on the iPhone the same
/// header as Settings), and closing is a dismiss, so there is no Cancel
/// button. The caller owns capture and delivery: it passes the screenshot
/// JPEG (or nil) and whether it starts included — on by default, and off
/// when the Live browser or desktop view is on screen, which only the caller
/// can know. `onSend` receives the trimmed note and the screenshot to attach,
/// or nil when the owner turned it off; the sheet dismisses when `onSend`
/// returns, and stays with the note intact when it throws.
public struct ReportSheet: View {
    private let screenshot: Data?
    private let onSend: (String, Data?) async throws -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var note: String
    @State private var includeScreenshot: Bool
    @State private var isSending: Bool
    @State private var saveFailed: Bool
    @FocusState private var isNoteFocused: Bool

    public init(
        screenshotJPEG: Data?,
        includeScreenshotInitially: Bool,
        onSend: @escaping (String, Data?) async throws -> Void
    ) {
        self.screenshot = screenshotJPEG
        self.onSend = onSend
        _note = State(initialValue: "")
        _includeScreenshot = State(
            initialValue: includeScreenshotInitially && screenshotJPEG != nil
        )
        _isSending = State(initialValue: false)
        _saveFailed = State(initialValue: false)
    }

    public var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if saveFailed {
                        MaxInlineError(
                            message: String(localized: localized("The report could not be saved.", table: "Reports")),
                            action: MaxStateAction(
                                title: localized("Try again", table: "Shared"), isRunning: isSending,
                                perform: send
                            )
                        )
                        .padding(.bottom, 16)
                    }
                    noteField
                    noteLimit
                    if let screenshot {
                        screenshotCard(screenshot)
                            .padding(.top, MaxTheme.Spacing.settingsSectionGap)
                    }
                    SettingsFooter(
                        localized(
                            "Your note, the screen you were on, app and device details, recent diagnostics and the screenshot (if on) are attached. Reports are saved on your Mac; if an AI assistant reads one to fix the problem, its contents go to that assistant’s model provider.", table: "Reports"
                        )
                    )
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, MaxTheme.Spacing.screenMargin)
            }
            .scrollIndicators(.hidden)
            .scrollEdgeEffectStyle(.soft, for: .vertical)
            sendButton
                .padding(MaxTheme.Spacing.screenMargin)
        }
        .frame(minWidth: 320, maxWidth: 560, minHeight: 420)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .environment(\.maxStateFill, .groupedSurface)
        .onAppear { isNoteFocused = true }
    }

    /// The editor's vertical padding, so its first line starts 12 pt into
    /// the card on both platforms: the iPhone's text view insets its text
    /// by 8 pt itself, the Mac's not at all.
    #if os(macOS)
        private static let editorVerticalPadding: CGFloat = 12
    #else
        private static let editorVerticalPadding: CGFloat = 4
    #endif

    /// The note in a grouped card. The placeholder sits exactly where the
    /// editor draws its first line, so the caret starts on it.
    private var noteField: some View {
        ZStack(alignment: .topLeading) {
            if note.isEmpty {
                MaxTheme.text(
                    localized("What happened? Describe it briefly", table: "Reports"), style: .body,
                    color: .textTertiary
                )
                .padding(.horizontal, 13)
                .padding(.vertical, 12)
                .accessibilityHidden(true)
            }
            TextEditor(text: $note)
                .font(MaxTheme.TextStyle.body.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .scrollContentBackground(.hidden)
                .padding(.horizontal, 8)
                .padding(.vertical, Self.editorVerticalPadding)
                .frame(minHeight: 140)
                .focused($isNoteFocused)
                .accessibilityLabel(Text(localized("What went wrong?", table: "Reports")))
                .accessibilityIdentifier("report-note-field")
        }
        .background(
            MaxTheme.ColorToken.groupedSurface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    /// Nothing while the note is comfortably short; the count from 3500
    /// characters, and why Send is off once the note is over 4000.
    @ViewBuilder
    private var noteLimit: some View {
        let count = trimmedNote.unicodeScalars.count
        if count > ReportNoteLimit.maximum {
            HStack(spacing: 8) {
                MaxIcon.alert.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                    .accessibilityHidden(true)
                MaxTheme.text(
                    localized("Keep the note to 4000 characters or fewer.", table: "Reports"), style: .caption
                )
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, 8)
        } else if count >= ReportNoteLimit.countShownFrom {
            MaxTheme.verbatim("\(count) / \(ReportNoteLimit.maximum)", style: .caption)
                .frame(maxWidth: .infinity, alignment: .trailing)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 8)
        }
    }

    /// The screenshot as a thumbnail in its own shape (a tall phone screen,
    /// a wide Mac window), what happens to it, and one switch to leave it out.
    private func screenshotCard(_ data: Data) -> some View {
        SettingsCard {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                thumbnail(data)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.text(localized("Screenshot", table: "Reports"), style: .body)
                    MaxTheme.text(
                        includeScreenshot
                            ? localized("Will be attached", table: "Reports") : localized("Won’t be attached", table: "Reports"),
                        style: .caption
                    )
                }
                Spacer(minLength: 8)
                Toggle(isOn: $includeScreenshot) {
                    Text(localized("Include screenshot", table: "Reports"))
                }
                .labelsHidden()
                .toggleStyle(.maxSwitch)
            }
            .padding(.vertical, 12)
            .settingsRowFrame()
        }
    }

    @ViewBuilder
    private func thumbnail(_ data: Data) -> some View {
        if case let (image, pixels)? = platformImage(data) {
            let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)
            let size = Self.thumbnailSize(for: pixels)
            image
                .resizable()
                .frame(width: size.width, height: size.height)
                .clipShape(shape)
                .overlay { shape.strokeBorder(MaxTheme.ColorToken.groupedSeparator.color, lineWidth: 1) }
                .opacity(includeScreenshot ? 1 : 0.4)
                .accessibilityHidden(true)
        }
    }

    /// The screenshot's own shape scaled to fit 132 × 88 pt: a phone screen
    /// comes out tall and narrow, a Mac window wide.
    private static func thumbnailSize(for pixels: CGSize) -> CGSize {
        let scale = min(132 / pixels.width, 88 / pixels.height)
        return CGSize(width: (pixels.width * scale).rounded(), height: (pixels.height * scale).rounded())
    }

    /// The decoded screenshot and its size, or nil when the data is not an
    /// image with an area.
    private func platformImage(_ data: Data) -> (Image, CGSize)? {
        #if os(macOS)
            guard let image = NSImage(data: data), image.size.width > 0, image.size.height > 0 else {
                return nil
            }
            return (Image(nsImage: image), image.size)
        #else
            guard let image = UIImage(data: data), image.size.width > 0, image.size.height > 0 else {
                return nil
            }
            return (Image(uiImage: image), image.size)
        #endif
    }

    /// One full-width capsule: prominent glass tinted ink when the note
    /// can go, plain glass with a dimmed label while it cannot, a spinner
    /// while it saves.
    private var sendButton: some View {
        Button(action: send) {
            ZStack {
                MaxTheme.text(
                    localized("Send", table: "Shared"), style: .body,
                    color: canSend ? .background : .textTertiary
                )
                .opacity(isSending ? 0 : 1)
                if isSending {
                    ProgressView().controlSize(.small)
                }
            }
            .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.settingsRowHeight)
            .modifier(ReportSendGlass(isPrimary: canSend || isSending))
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(!canSend)
        .accessibilityIdentifier("report-send-button")
    }

    private var trimmedNote: String {
        note.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var canSend: Bool {
        !isSending && (1...ReportNoteLimit.maximum).contains(trimmedNote.unicodeScalars.count)
    }

    private func send() {
        isSending = true
        let attached = includeScreenshot ? screenshot : nil
        Task {
            do {
                try await onSend(trimmedNote, attached)
                dismiss()
            } catch {
                // The owner sees a plain sentence; the cause goes to the log.
                outboxLogger.error(
                    "report_save_failed error=\(String(describing: error), privacy: .public)"
                )
                saveFailed = true
                isSending = false
            }
        }
    }
}

/// The note's length limits: the most a report may carry, and where the
/// sheet starts showing the count.
enum ReportNoteLimit {
    static let maximum = 4000
    static let countShownFrom = 3500
}


/// The Send capsule's glass: prominent and tinted ink while the note can
/// go, plain glass over the grouped page while it cannot.
private struct ReportSendGlass: ViewModifier {
    let isPrimary: Bool

    func body(content: Content) -> some View {
        if isPrimary {
            content.maxProminentGlassSurface(
                Capsule(), tint: MaxTheme.ColorToken.textPrimary.color
            )
        } else {
            content.maxGlassSurface(
                Capsule(), fill: .groupedSurface, border: .groupedSeparator
            )
        }
    }
}
