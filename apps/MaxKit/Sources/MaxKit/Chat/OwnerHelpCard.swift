import SwiftUI

/// The card for a step only the owner may pass (task 249): the kind
/// and the one way on, the live view. It takes no input itself.
public struct OwnerHelpCard: View {
    private let request: ChatHelpRequest
    private let onOpenLiveView: () -> Void
    @Environment(\.locale) private var locale

    public init(request: ChatHelpRequest, onOpenLiveView: @escaping () -> Void) {
        self.request = request
        self.onOpenLiveView = onOpenLiveView
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                ChatCardIcon(icon: .hand)
                MaxTheme.verbatim(helpTitleText(kind: request.kind, locale: locale), style: .rowTitle)
                .accessibilityIdentifier("help-card-title")
            }
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
    }

    @ViewBuilder
    private var footer: some View {
        switch request.status {
        case .pending:
            MaxTheme.text(
                localized("Finish this step in the live view, then tap Continue. Nothing you type there is saved or logged.", table: "Chat"),
                style: .caption)
            ChatCardButton(title: localized("Open live view", table: "Chat"), fill: .link, ink: nil) {
                onOpenLiveView()
            }
            .accessibilityIdentifier("help-card-open-live")
        case .continued:
            caption(localized("You finished this step", table: "Chat"), identifier: "help-card-continued")
        case .stopped, .unknown:
            caption(
                request.status == .stopped
                    ? localized("Stopped", table: "ActivityActions")
                    : localized("Unknown", table: "Shared"),
                identifier: "help-card-ended")
        }
    }

    private func caption(_ title: LocalizedStringResource, identifier: String) -> some View {
        MaxTheme.text(title, style: .caption, color: .textSecondary)
            .accessibilityIdentifier(identifier)
    }
}

/// The card's title, worded from the kind alone: the event carries no
/// page text, so nothing untrusted fills a slot.
public func helpTitleText(kind: HelpKind, locale: Locale) -> String {
    let key: String.LocalizationValue =
        switch kind {
        case .login: "Max needs you to sign in"
        case .captcha: "Max needs you to pass a check"
        case .payment: "Max needs you to finish a payment"
        case .unknown: "Information needed"
        }
    return String(localized: LocalizedStringResource(key, table: "Chat", locale: locale, bundle: .module))
}
