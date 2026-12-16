import MaxKit
import SwiftUI

/// The iPhone's Needs you list: everything that waits on the owner, oldest
/// first, each row with its kind's sentence over the item's title.
struct NeedsYouSheet: View {
    let model: IOSNeedsYouModel
    let client: MaxClient
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            content
                .navigationTitle(Text(verbatim: NeedsYouCopy.title))
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Close") { dismiss() }
                            .accessibilityIdentifier("needs-you-close")
                    }
                }
        }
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
            VStack(spacing: 12) {
                message(verbatim: failure)
                    .accessibilityIdentifier("needs-you-error")
                Button("Try again") {
                    Task { await model.load(client: client) }
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .accessibilityIdentifier("needs-you-retry")
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if model.items.isEmpty {
            MaxStateView(
                icon: .bell, title: NeedsYouCopy.emptyTitle,
                message: NeedsYouCopy.emptyMessage, action: nil
            )
            .accessibilityIdentifier("needs-you-empty")
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        } else {
            List(model.items) { item in
                row(item)
            }
            .listStyle(.plain)
            .accessibilityIdentifier("needs-you-list")
        }
    }

    private func message(_ resource: LocalizedStringResource) -> some View {
        MaxTheme.text(resource, style: .rowSubtitle, color: .textSecondary)
            .multilineTextAlignment(.center)
    }

    // The label matters: an unlabeled String overload would take the
    // literals above too, and they would render verbatim, unlocalized
    // (task 900).
    private func message(verbatim text: String) -> some View {
        MaxTheme.verbatim(text, style: .rowSubtitle, color: .textSecondary)
            .multilineTextAlignment(.center)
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
