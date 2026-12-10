import MaxKit
import SwiftUI

/// The Approvals inspector panel: the open chat's ask-first switch, the
/// approvals waiting for the owner, and the decided history under them.
///
/// The Mac form of the iOS Approvals segment, on the same `ApprovalsSession`
/// and presentation helpers. It reloads while it is open, so an approval a
/// scheduled run raises with no chat open still lands here, and a decision
/// made from a notification moves its row into the history.
struct ApprovalsInspector: View {
    @Bindable var session: ApprovalsSession
    @Bindable var chatSession: ChatSession

    var body: some View {
        List {
            Section {
                askFirstRow
            }
            if let errorText = session.errorText {
                Section {
                    errorRow(errorText)
                }
            }
            if session.isLoading && !session.hasLoaded {
                Section {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                        .accessibilityLabel("Loading approvals")
                }
            } else if session.hasLoaded {
                if !session.pending.isEmpty {
                    Section("Waiting for you") {
                        ForEach(session.pending) { approval in
                            pendingRow(approval)
                        }
                    }
                }
                Section("History") {
                    if session.history.isEmpty {
                        MaxTheme.text("No approvals yet.", style: .rowSubtitle)
                    } else {
                        ForEach(session.history) { approval in
                            historyRow(approval)
                        }
                    }
                }
            }
        }
        .task { await reloadWhileOpen() }
    }

    /// Reloads every 5 s while the panel is open, matching the notification
    /// poll, so waiting approvals appear without reopening the panel.
    private func reloadWhileOpen() async {
        while !Task.isCancelled {
            await session.load()
            try? await Task.sleep(for: .seconds(5))
        }
    }

    // MARK: - The ask-first switch

    private var askFirstRow: some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle(isOn: askFirst) {
                MaxTheme.text("Ask before risky actions", style: .body)
            }
            .tint(MaxTheme.ColorToken.statusGreen.color)
            .disabled(chatSession.approvalMode == nil)
            MaxTheme.text(
                "Max asks before paying, sending, deleting or changing system settings in this chat.",
                style: .caption
            )
            .fixedSize(horizontal: false, vertical: true)
            if let error = chatSession.approvalModeError {
                MaxTheme.verbatim(error, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .padding(.vertical, 4)
    }

    /// The switch reads the open chat's mode and writes the other one through
    /// maxd; a failed write leaves the mode, and so the switch, as it was.
    /// With no chat open the mode is nil and the switch rests, while the
    /// waiting rows below still work for scheduled runs.
    private var askFirst: Binding<Bool> {
        Binding(
            get: { chatSession.approvalMode == .askRisky },
            set: { isOn in
                Task { await chatSession.setApprovalMode(isOn ? .askRisky : .fullAuto) }
            }
        )
    }

    // MARK: - Waiting and history

    private func pendingRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                ChatCardIcon(icon: presentation.icon)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(approval.summary, style: .body)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            .accessibilityElement(children: .combine)
            HStack(spacing: 8) {
                Button("Allow") {
                    Task { await session.decide(id: approval.id, allow: true) }
                }
                .buttonStyle(.borderedProminent)
                Button("Deny") {
                    Task { await session.decide(id: approval.id, allow: false) }
                }
                .buttonStyle(.bordered)
            }
            .disabled(session.decidingIDs.contains(approval.id))
        }
        .padding(.vertical, 4)
    }

    private func historyRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return HStack(alignment: .top, spacing: 10) {
            ChatCardIcon(icon: presentation.icon)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(approval.summary, style: .body)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 6) {
                    MaxTheme.verbatim(
                        presentation.statusText, style: .caption,
                        color: presentation.statusColor
                    )
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    /// The category and the relative time, as one caption line.
    private func metaLine(_ approval: Approval) -> String {
        guard let date = approvalDisplayDate(approval) else {
            return approval.category.label
        }
        let time = relativeTimeText(date, now: .now, calendar: .current, locale: .current)
        return "\(approval.category.label) · \(time)"
    }

    private func errorRow(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim(text, style: .caption, color: .destructive)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Button("Try again") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
        }
    }
}
