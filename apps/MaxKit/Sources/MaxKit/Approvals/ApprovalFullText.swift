import Foundation
import Observation
import SwiftUI

/// The full-text approval gate (task 361): text the owner approves rides
/// verbatim in the optional `full_text` field, beside the excerpt detail
/// row with the same label. The card previews the full row's first lines
/// in place of the excerpt; when the preview cuts anything, Allow stays
/// disabled until the owner opened the full text and, if it scrolls,
/// reached its end. Deny is never gated. Read state is in memory per
/// approval and row, shared by the chat card, the iOS segment and the
/// Mac inspector, and resets when the value changes or the app
/// relaunches.

/// How much of a full-text row the card preview shows whole: at most six
/// lines and 280 characters, the old excerpt's bound. A row inside both
/// is read on the card itself and needs no sheet.
public func approvalFullTextIsCut(_ value: String) -> Bool {
    value.count > 280 || value.split(separator: "\n", omittingEmptySubsequences: false).count > 6
}

/// The card preview of a full-text row: its first lines with hidden
/// characters visible, cut with an ellipsis when it does not fit whole.
public func approvalFullTextPreview(_ value: String) -> String {
    let lines = value.components(separatedBy: "\n")
    var preview = visibleApprovalText(lines.prefix(6).joined(separator: "\n"))
    if preview.count > 280 {
        preview = String(preview.prefix(279)) + "…"
    } else if lines.count > 6 {
        preview += "\n…"
    }
    return preview
}

/// Approval text with every hidden or control character shown as a
/// visible placeholder, never dropped or executed as formatting: bidi,
/// zero-width and format characters and other controls read as
/// `⟨U+202E⟩`, a tab as `→` plus spaces, trailing spaces as `·` each,
/// and a carriage return as `⟨CR⟩`. The original is untouched; this is
/// only how it renders, so VoiceOver speaks the placeholder too.
public func visibleApprovalText(_ value: String) -> String {
    value.components(separatedBy: "\n").map { line in
        var shown = ""
        let scalars = Array(line.unicodeScalars)
        for (index, scalar) in scalars.enumerated() {
            switch scalar {
            case "\t": shown += "→   "
            case "\r": shown += "⟨CR⟩"
            case " " where scalars[index...].allSatisfy({ $0 == " " }): shown += "·"
            default:
                shown += isHiddenApprovalScalar(scalar)
                    ? "⟨U+\(String(scalar.value, radix: 16, uppercase: true).paddedToFour)⟩"
                    : String(scalar)
            }
        }
        return shown
    }.joined(separator: "\n")
}

private extension String {
    var paddedToFour: String { count >= 4 ? self : String(repeating: "0", count: 4 - count) + self }
}

private func isHiddenApprovalScalar(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.properties.generalCategory {
    case .control, .format, .lineSeparator, .paragraphSeparator, .unassigned:
        return true
    case .spaceSeparator:
        return scalar != " "
    default:
        // Default-ignorable marks outside the format category: variation
        // selectors and the combining grapheme joiner.
        return scalar.value == 0x034F || (0xFE00...0xFE0F).contains(scalar.value)
            || (0xE0100...0xE01EF).contains(scalar.value)
    }
}

/// Which full-text rows the owner has read whole, in memory only.
@MainActor
@Observable
public final class ApprovalFullTextGate {
    public static let shared = ApprovalFullTextGate()
    private var readFingerprints: [String: Int] = [:]

    public init() {}

    public func isRead(approvalID: String, row: ApprovalFullTextRow) -> Bool {
        readFingerprints[key(approvalID, row)] == fingerprint(row)
    }

    public func markRead(approvalID: String, row: ApprovalFullTextRow) {
        readFingerprints[key(approvalID, row)] = fingerprint(row)
    }

    private func key(_ approvalID: String, _ row: ApprovalFullTextRow) -> String {
        "\(approvalID)|\(row.label)"
    }

    /// Length and hash: a changed value is a new text to read.
    private func fingerprint(_ row: ApprovalFullTextRow) -> Int {
        var hasher = Hasher()
        hasher.combine(row.value.count)
        hasher.combine(row.value)
        return hasher.finalize()
    }
}

/// Whether Allow may be tapped for this approval: every cut full-text
/// row read whole. A detail row kind this build does not know carrying
/// a long value never opens either: the owner can only deny what the
/// app cannot show whole.
@MainActor
public func approvalFullTextGateOpen(
    approvalID: String, details: [ApprovalDetail], fullText: [ApprovalFullTextRow]
) -> Bool {
    let rowsRead = fullText.allSatisfy { row in
        row.sensitive || !approvalFullTextIsCut(row.value)
            || ApprovalFullTextGate.shared.isRead(approvalID: approvalID, row: row)
    }
    let kindsKnown = details.allSatisfy { detail in
        detail.kind == "detail" || detail.kind == "command" || detail.kind == nil
            || detail.value.count <= 280
    }
    return rowsRead && kindsKnown
}

/// The full text itself: verbatim, selectable, long lines wrapping, with
/// Deny and Allow in the footer. Allow enables once the owner reached
/// the end (opening is enough when the whole text fits the sheet) and
/// every other cut row of the approval was read too.
public struct ApprovalFullTextSheet: View {
    private let approvalID: String
    private let title: String
    private let row: ApprovalFullTextRow
    private let details: [ApprovalDetail]
    private let fullText: [ApprovalFullTextRow]
    private let onDecide: ((Bool) -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var contentHeight: CGFloat = 0
    @State private var containerHeight: CGFloat = 0

    public init(
        approvalID: String, title: String, row: ApprovalFullTextRow,
        details: [ApprovalDetail], fullText: [ApprovalFullTextRow],
        onDecide: ((Bool) -> Void)?
    ) {
        self.approvalID = approvalID
        self.title = title
        self.row = row
        self.details = details
        self.fullText = fullText
        self.onDecide = onDecide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .keyboardShortcut(.cancelAction)
                .accessibilityLabel(Text(localized("Close", table: "Shared")))
                .accessibilityIdentifier("approval-full-text-close")
                MaxTheme.verbatim(title, style: .sheetTitle)
                    .frame(maxWidth: .infinity, alignment: .center)
                Color.clear.frame(width: 44, height: 44)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    MaxTheme.verbatim(visibleApprovalText(row.value), style: .code)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Color.clear.frame(height: 1)
                        .accessibilityElement()
                        .accessibilityIdentifier("approval-full-text-end")
                }
                .padding(12)
                .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { _, height in
                    contentHeight = height
                    markReadIfFits()
                }
            }
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { _, height in
                containerHeight = height
                markReadIfFits()
            }
            .accessibilityIdentifier("approval-full-text-scroll")
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
            )
            .onScrollGeometryChange(for: Bool.self, of: { geometry in
                geometry.contentSize.height <= geometry.containerSize.height + 1
                    || geometry.contentOffset.y + geometry.containerSize.height
                        >= geometry.contentSize.height - 1
            }) { _, atEnd in
                if atEnd { markRead() }
            }
            if let onDecide {
                HStack(spacing: 8) {
                    ChatCardButton(title: localized("Deny", table: "Chat"), fill: .surfaceMuted, ink: .textPrimary) {
                        dismiss()
                        onDecide(false)
                    }
                    .accessibilityIdentifier("approval-full-text-deny")
                    ChatCardButton(title: localized("Allow", table: "Shared"), fill: .link, ink: nil) {
                        dismiss()
                        onDecide(true)
                    }
                    .disabled(!approvalFullTextGateOpen(approvalID: approvalID, details: details, fullText: fullText))
                    .accessibilityIdentifier("approval-full-text-allow")
                }
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .accessibilityIdentifier("approval-full-text-sheet")
        #if os(iOS)
            .presentationDetents([.large])
            .presentationCornerRadius(MaxTheme.Radius.sheet)
            .presentationBackground(MaxTheme.ColorToken.surface.color)
        #else
            .frame(width: 640, height: 560)
        #endif
    }

    /// Opening is enough when the whole text fits the sheet: nothing
    /// scrolls, so there is no end to reach.
    private func markReadIfFits() {
        if contentHeight > 0, containerHeight > 0, contentHeight <= containerHeight + 1 {
            markRead()
        }
    }

    private func markRead() {
        guard !ApprovalFullTextGate.shared.isRead(approvalID: approvalID, row: row)
        else { return }
        ApprovalFullTextGate.shared.markRead(approvalID: approvalID, row: row)
        AccessibilityNotification.Announcement(
            String(localized: localized("End of the full text. Allow is available.", table: "Approvals"))
        ).post()
    }
}
