import SwiftUI

/// The line under the assistant's name on the iPhone profile and the Mac
/// inspector: why the last rename (or reload) of IDENTITY.md did not land
/// (review-423). A conflict outside the editor offers Reload, the only thing
/// that clears it and turns the rename pencil back on; any other failure is
/// the glyph and the sentence alone, as the editor shows them. Empty when
/// there is nothing to say.
public struct IdentityNameNotice: View {
    @Bindable var session: MemoryDocumentSession

    public init(session: MemoryDocumentSession) {
        self.session = session
    }

    public var body: some View {
        if let message = identityNameNotice(
            issue: session.issue, hasDocument: session.document != nil, editing: session.editing
        ) {
            Group {
                if identityRenameOffersReload(conflict: session.conflict, editing: session.editing) {
                    MaxInlineError(message: message, action: reload)
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        MaxIcon.alert.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 14, height: 14)
                            .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                            .accessibilityHidden(true)
                        MaxTheme.verbatim(message, style: .caption)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .accessibilityIdentifier("identity-name-notice")
        }
    }

    private var reload: MaxStateAction {
        MaxStateAction(title: localized("Reload", table: "Memory"), isRunning: session.working) {
            Task { await session.load() }
        }
    }
}
