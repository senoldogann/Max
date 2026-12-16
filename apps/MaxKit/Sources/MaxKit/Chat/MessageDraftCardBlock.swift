import SwiftUI

/// A message draft under a reply (task 866): recipient, preview and the
/// pending Send, Edit and Discard actions; sent or discarded folds to one line.
public struct MessageDraftCardBlock: View {
    private let card: MessageDraftCard
    private let canAct: Bool
    private let onAction: ((MessageDraftAction) async throws -> MessageDraftOut)?
    @State private var review: MessageDraftReviewState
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
        _review = State(initialValue: MessageDraftReviewState(card: card))
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            recipientRow
            if isPending && review.isEditing {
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
            if review.status == .sent || review.status == .discarded { confirmation }
        }
        .padding(12)
        .frame(maxWidth: maxWidth, alignment: .leading)
        .chatCardSurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("message-draft-card")
        .task(id: "\(card.id):\(canAct)") { await load() }
    }

    private var isPending: Bool {
        if case .pending = review.status { return true }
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
        switch review.status {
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
    /// The exact recipient, always readable in full before Send (task 939):
    /// it wraps with no line limit or truncation at any window width or
    /// Dynamic Type size, stays selectable, and VoiceOver reads the full
    /// value from the row's accessibility value.
    private var recipientRow: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            MaxTheme.text(localized("To", table: "Chat"), style: .caption, color: .textSecondary)
                .fixedSize()
            MaxTheme.verbatim(review.recipient.isEmpty ? "—" : review.recipient, style: .body)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
        .accessibilityValue(Text(review.recipient.isEmpty ? "—" : review.recipient))
        .accessibilityIdentifier("message-draft-to")
    }
    private var preview: some View {
        MaxTheme.verbatim(review.text, style: .body, color: .textPrimary)
            .lineLimit(review.isLoaded ? nil : 6)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
            .accessibilityIdentifier("message-draft-preview")
    }
    private var editor: some View {
        TextEditor(text: $review.editText)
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
                fill: Color(pair: tokens.accent), identifier: "message-draft-send",
                disabled: review.sendRevision == nil
            ) {
                guard let revision = review.sendRevision else { return }
                perform(.send(revision: revision))
            }
            actionButton(
                softText(localized("Edit", table: "Shared")),
                fill: MaxTheme.ColorToken.surfaceMuted.color, identifier: "message-draft-edit",
                disabled: !review.isLoaded
            ) {
                review.beginEdit()
                errorText = nil
            }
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
                disabled: review.editText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ) { perform(.edit(review.editText)) }
            actionButton(
                softText(localized("Cancel", table: "Shared")),
                fill: MaxTheme.ColorToken.surfaceMuted.color, identifier: "message-draft-cancel"
            ) { review.editText = review.text; errorText = nil; review.isEditing = false }
        }
    }
    private var confirmation: some View {
        MaxTheme.text(
            review.status == .sent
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
    private func load() async {
        guard canAct, let onAction else { return }
        do {
            review.apply(try await onAction(.load))
            errorText = nil
        } catch {
            errorText = ownerFacingErrorText(for: error)
        }
    }
    private func perform(_ action: MessageDraftAction) {
        guard !isWorking, let onAction else { return }
        isWorking = true
        errorText = nil
        Task {
            defer { isWorking = false }
            do {
                review.apply(try await onAction(action))
            } catch {
                errorText = ownerFacingErrorText(for: error)
                guard isDraftChanged(error) else { return }
                do {
                    review.apply(try await onAction(.load))
                } catch {
                    errorText = ownerFacingErrorText(for: error)
                }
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
