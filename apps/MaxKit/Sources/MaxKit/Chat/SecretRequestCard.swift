import SwiftUI

/// The private card Max shows in the chat when it needs a secret: who
/// is asking, why, and a secure field the owner types into. The value
/// lives only in this view's field state, starts empty every time the
/// card appears (never pre-filled), and is cleared the moment Save or
/// Cancel is tapped; it is never part of the transcript. Saving sends
/// it to the vault on the Mac, signed like an approval allow; Max
/// itself never sees it.
public struct SecretRequestCard: View {
    private let request: ChatSecretRequest
    private let onSave: (String) -> Void
    private let onCancel: () -> Void
    @State private var value: String = ""
    @Environment(\.locale) private var locale

    public init(
        request: ChatSecretRequest,
        onSave: @escaping (String) -> Void,
        onCancel: @escaping () -> Void
    ) {
        self.request = request
        self.onSave = onSave
        self.onCancel = onCancel
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            MaxTheme.verbatim(request.reason, style: .caption)
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: .keyRound)
            MaxTheme.verbatim(
                secretTitleText(kind: request.kind, site: request.site, locale: locale),
                style: .rowTitle
            )
            .accessibilityIdentifier("secret-card-title")
        }
    }

    @ViewBuilder
    private var footer: some View {
        switch request.status {
        case .pending:
            VStack(alignment: .leading, spacing: 8) {
                MaxTheme.verbatim(request.label, style: .caption)
                SecureField(text: $value, prompt: Text(verbatim: fieldPlaceholder)) {
                    Text(verbatim: fieldPlaceholder)
                }
                    .autocorrectionDisabled()
                    #if os(iOS)
                        .textContentType(fieldContentType)
                        .textInputAutocapitalization(.never)
                    #endif
                    .disabled(request.isDeciding)
                    .accessibilityIdentifier("secret-card-field")
                VStack(spacing: 4) {
                    ChatCardButton(title: localized("Save to vault", table: "Chat"), fill: .link, ink: nil) {
                        let typed = value
                        value = ""
                        onSave(typed)
                    }
                    .disabled(request.isDeciding || value.isEmpty)
                    .accessibilityIdentifier("secret-card-save")
                    Button {
                        value = ""
                        onCancel()
                    } label: {
                        MaxTheme.text(localized("Never mind", table: "Chat"), style: .body, color: .textPrimary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .maxPointerCursor()
                    .disabled(request.isDeciding)
                    .accessibilityIdentifier("secret-card-cancel")
                }
                if let error = request.decisionError {
                    MaxTheme.verbatim(error, style: .caption)
                        .textSelection(.enabled)
                }
            }
        case .saved:
            HStack(spacing: 8) {
                MaxIcon.lock.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.text(
                    localized("Saved to the vault on your Mac", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
            }
            .accessibilityIdentifier("secret-card-saved")
        case .cancelled:
            MaxTheme.text(localized("Cancelled", table: "Chat"), style: .caption, color: .textSecondary)
        case .expired:
            MaxTheme.text(localized("Expired", table: "Shared"), style: .caption, color: .textSecondary)
        case .unknown:
            MaxTheme.text(localized("Unknown", table: "Shared"), style: .caption, color: .textSecondary)
        }
    }

    private var fieldPlaceholder: String {
        let key: String.LocalizationValue =
            switch request.kind {
            case .apiKey: "API key"
            case .code: "Code"
            case .password, .unknown: "Password"
            }
        return String(localized: LocalizedStringResource(key, table: "Chat", locale: locale, bundle: .module))
    }

    #if os(iOS)
        private var fieldContentType: UITextContentType? {
            switch request.kind {
            case .password, .unknown: return .password
            case .code: return .oneTimeCode
            case .apiKey: return nil
            }
        }
    #endif
}

/// The card's title, worded here from the kind and the site Max named,
/// so the owner reads who is asking in their own language. The site is
/// untrusted text and only fills the named slot.
public func secretTitleText(kind: SecretKind, site: String, locale: Locale) -> String {
    let key: String.LocalizationValue =
        switch kind {
        case .apiKey: "Max is asking for your \(site) API key"
        case .code: "Max is asking for your \(site) code"
        case .password, .unknown: "Max is asking for your \(site) password"
        }
    return String(localized: LocalizedStringResource(key, table: "Chat", locale: locale, bundle: .module))
}
