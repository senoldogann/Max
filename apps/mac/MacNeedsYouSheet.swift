import MaxKit
import SwiftUI

/// The Mac's Needs you list: everything that waits on the owner, oldest first,
/// each row with its kind's sentence over the item's title. The sheet reads the
/// engine on open; an older engine says so, a failure offers Try again and an
/// empty list says nothing waits.
struct MacNeedsYouSheet: View {
    let model: MacNeedsYouModel
    let client: MaxClient
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                MaxTheme.verbatim(NeedsYouCopy.title, style: .screenTitle)
                Spacer()
                Button("Close") { dismiss() }
                    .accessibilityIdentifier("needs-you-close")
            }
            content
        }
        .padding(20)
        .frame(minWidth: 420, idealWidth: 520, minHeight: 280, idealHeight: 380)
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("needs-you-sheet")
        .task { await model.load(client: client) }
    }

    @ViewBuilder
    private var content: some View {
        if model.isLoading, model.list == nil {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if model.isUnavailable {
            message("This Mac's Max is older than the Needs you list. Update Max on the Mac.")
                .accessibilityIdentifier("needs-you-unavailable")
        } else if let failure = model.failure, model.list == nil {
            VStack(alignment: .leading, spacing: 8) {
                message(verbatim: failure)
                    .accessibilityIdentifier("needs-you-error")
                Button("Try again") {
                    Task { await model.load(client: client) }
                }
                .accessibilityIdentifier("needs-you-retry")
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else if model.items.isEmpty {
            MaxStateView(
                icon: .bell, title: NeedsYouCopy.emptyTitle,
                message: NeedsYouCopy.emptyMessage, action: nil
            )
            .accessibilityIdentifier("needs-you-empty")
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(model.items) { item in
                        row(item)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityIdentifier("needs-you-list")
        }
    }

    private func message(_ resource: LocalizedStringResource) -> some View {
        MaxTheme.text(resource, style: .rowSubtitle, color: .textSecondary)
    }

    // The label matters: an unlabeled String overload would take the
    // literals above too, and they would render verbatim, unlocalized
    // (task 900).
    private func message(verbatim text: String) -> some View {
        MaxTheme.verbatim(text, style: .rowSubtitle, color: .textSecondary)
    }

    private func row(_ item: NeedsYouItem) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            MaxTheme.verbatim(NeedsYouCopy.sentence(for: item.kind), style: .caption, color: .textSecondary)
            MaxTheme.verbatim(item.title, style: .body)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("needs-you-item-\(item.kind.rawValue)")
    }
}
