import SwiftUI

/// A message draft under a reply (task 866): recipient, preview and the
/// pending Send, Edit and Discard actions; sent or discarded folds to one line.
public struct MessageDraftCardBlock: View {
    private let card: MessageDraftCard
    private let canAct: Bool
    private let onAction: ((MessageDraftAction) async throws -> MessageDraftOut)?
    @State private var status: MessageDraftStatus = .pending
    @State private var text: String
    @State private var editText: String
    @State private var isEditing = false
    @State private var isWorking = false
    @State private var errorText: String?
    @FocusState private var editFocused: Bool
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    public init(
        _ card: MessageDraftCard, canAct: Bool = true,
        onAction: ((MessageDraftAction) async throws -> MessageDraftOut)? = nil
    ) {
        self.card = card
        self.canAct = canAct
        self.onAction = onAction
        _text = State(initialValue: card.preview)
        _editText = State(initialValue: card.preview)
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            recipientRow
            if isPending && isEditing {
                editor
                editingActions
            } else {
                preview
                if isPending && canAct && onAction != nil { pendingActions }
            }
            if let errorText {
                MaxTheme.verbatim(errorText, style: .caption, color: .destructiveText)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("message-draft-error")
            }
            if status == .sent || status == .discarded { confirmation }
        }
        .padding(12)
        .frame(maxWidth: maxWidth, alignment: .leading)
        .chatCardSurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("message-draft-card")
    }

    private var isPending: Bool {
        if case .pending = status { return true }
        return false
    }

    private var tokens: AppearanceTokens { appearance?.tokens ?? .default }
    private var header: some View {
        HStack(spacing: 6) {
            MaxIcon.chat.view(size: MaxTheme.Spacing.smallIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.text(localized("Message draft", table: "Chat"), style: .rowTitle)
                .lineLimit(1)
            Spacer(minLength: 8)
            if isWorking {
                ProgressView().controlSize(.small)
                    .tint(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
            }
            statusPill
        }
    }
    private var statusPill: some View {
        statusLabel
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .accessibilityIdentifier("message-draft-status")
    }
    private var statusLabel: Text {
        switch status {
        case .pending:
            return MaxTheme.text(localized("Draft", table: "Chat"), style: .caption, color: .textSecondary)
        case .sent:
            return MaxTheme.text(localized("Sent", table: "Chat"), style: .caption, color: .statusGreen)
        case .discarded:
            return MaxTheme.text(
                localized("Discarded", table: "Chat"), style: .caption, color: .textSecondary
            )
        case .unknown(let raw):
            return MaxTheme.verbatim(raw, style: .caption, color: .textSecondary)
        }
    }
    private var recipientRow: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            MaxTheme.text(localized("To", table: "Chat"), style: .caption, color: .textSecondary)
            MaxTheme.verbatim(card.recipient.isEmpty ? "—" : card.recipient, style: .body)
                .lineLimit(1)
                .truncationMode(.middle)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("message-draft-to")
    }
    private var preview: some View {
        MaxTheme.verbatim(text, style: .body, color: .textPrimary)
            .lineLimit(6)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
            .accessibilityIdentifier("message-draft-preview")
    }
    private var editor: some View {
        TextEditor(text: $editText)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .scrollContentBackground(.hidden)
            .padding(8)
            .frame(minHeight: 88)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 12, style: .continuous)
            )
            .focused($editFocused)
            .onAppear { editFocused = true }
            .accessibilityLabel(Text(localized("Message draft", table: "Chat")))
            .accessibilityIdentifier("message-draft-editor")
    }
    private var pendingActions: some View {
        HStack(spacing: 8) {
            actionButton(
                accentText(localized("Send", table: "Shared")),
                fill: Color(pair: tokens.accent), identifier: "message-draft-send"
            ) { perform(.send) }
            actionButton(
                softText(localized("Edit", table: "Shared")),
                fill: MaxTheme.ColorToken.surfaceMuted.color, identifier: "message-draft-edit"
            ) { editText = text; errorText = nil; isEditing = true }
            actionButton(
                softText(localized("Discard", table: "Chat")),
                fill: MaxTheme.ColorToken.surfaceMuted.color, identifier: "message-draft-discard"
            ) { perform(.discard) }
        }
    }
    private var editingActions: some View {
        HStack(spacing: 8) {
            actionButton(
                accentText(localized("Save", table: "Shared")),
                fill: Color(pair: tokens.accent), identifier: "message-draft-save",
                disabled: editText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ) { perform(.edit(editText)) }
            actionButton(
                softText(localized("Cancel", table: "Shared")),
                fill: MaxTheme.ColorToken.surfaceMuted.color, identifier: "message-draft-cancel"
            ) { editText = text; errorText = nil; isEditing = false }
        }
    }
    private var confirmation: some View {
        MaxTheme.text(
            status == .sent
                ? localized("Message sent", table: "Chat")
                : localized("Draft discarded", table: "Chat"),
            style: .caption, color: .textSecondary
        )
        .accessibilityIdentifier("message-draft-confirmation")
    }
    private func accentText(_ resource: LocalizedStringResource) -> Text {
        MaxTheme.text(resource, style: .namePill, colorPair: tokens.onAccent)
    }
    private func softText(_ resource: LocalizedStringResource) -> Text {
        MaxTheme.text(resource, style: .namePill, color: .textSecondary)
    }
    private func actionButton(
        _ label: Text, fill: Color, identifier: String, disabled: Bool = false,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            label
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity, minHeight: 44)
                .padding(.horizontal, 10)
                .background(fill, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .disabled(isWorking || disabled)
        .opacity(disabled ? 0.5 : 1)
        .accessibilityIdentifier(identifier)
    }
    private func perform(_ action: MessageDraftAction) {
        guard !isWorking, let onAction else { return }
        isWorking = true
        errorText = nil
        Task {
            defer { isWorking = false }
            do {
                let updated = try await onAction(action)
                status = updated.status
                text = updated.text
                editText = updated.text
                isEditing = false
            } catch {
                errorText = ownerFacingErrorText(for: error)
            }
        }
    }
    private var maxWidth: CGFloat {
        #if os(macOS)
        520
        #else
        .infinity
        #endif
    }
}
