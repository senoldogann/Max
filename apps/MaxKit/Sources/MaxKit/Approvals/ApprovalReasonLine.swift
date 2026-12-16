import SwiftUI

extension EnvironmentValues {
    @Entry public var openApprovalPermissions: (@MainActor @Sendable () -> Void)? = nil
}

struct ApprovalReasonLine: View {
    let reason: String?
    @Environment(\.locale) private var locale
    @Environment(\.openApprovalPermissions) private var open

    var body: some View {
        if let message = approvalReasonText(reason, locale: locale) {
            MaxTheme.verbatim(message, style: .caption, color: .textSecondary)
                .fixedSize(horizontal: false, vertical: true)
            if let open {
                Button { open() } label: {
                    MaxTheme.text(localized("View permissions", table: "Approvals"), style: .caption, color: .link)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityIdentifier("approval-view-permissions")
            }
        }
    }
}
