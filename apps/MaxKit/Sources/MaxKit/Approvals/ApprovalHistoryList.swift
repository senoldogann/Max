import SwiftUI

/// The decided-approval history shared by Settings, the iPhone profile
/// segment and the Mac inspector (task 859): day sections of calm rows,
/// identical consecutive approvals collapsed behind a "×N" badge.
public struct ApprovalHistoryList: View {
    public enum EmptyStyle { case full, compact }  // full state, or Mac panel form
    private let history: [Approval]
    private let emptyStyle: EmptyStyle
    @State private var selected: ApprovalHistoryGroup?
    @Environment(\.locale) private var locale
    public init(history: [Approval], emptyStyle: EmptyStyle = .full) {
        self.history = history; self.emptyStyle = emptyStyle }
    public var body: some View {
        #if os(macOS)
            list
        #else
            list.sheet(item: $selected) {
                ApprovalHistoryDetailView(group: $0).presentationDetents([.medium, .large])
            }
        #endif
    }
    @ViewBuilder private var list: some View {
        if history.isEmpty { emptyView } else {
            VStack(alignment: .leading, spacing: 24) {
                ForEach(approvalHistorySections(history, calendar: .current)) { section in
                    VStack(alignment: .leading, spacing: 0) {
                        MaxTheme.verbatim(dayTitle(section.day), style: .sectionHeader)
                            .accessibilityAddTraits(.isHeader)
                            .accessibilityIdentifier("approval-history-day-\(section.id)")
                            .padding(.bottom, 4)
                        ForEach(section.groups) { group in row(group) }
                    }
                }
            }
        }
    }
    @ViewBuilder private var emptyView: some View {
        switch emptyStyle {
        case .full:
            MaxStateView(icon: .shieldCheck,
                title: localized("No approvals yet.", table: "Approvals"),
                message: localized("When Max asks before a risky step, your answer is kept here.",
                                   table: "Approvals"),
                action: nil).accessibilityIdentifier("approvals-empty")
        case .compact:
            MaxCompactStateView(icon: .shieldCheck,
                title: localized("No approvals yet.", table: "Approvals")
            ).accessibilityIdentifier("approvals-empty")
        }
    }
    private func dayTitle(_ day: Date?) -> String {
        guard let day else { return undatedText(locale) }
        return activityDayTitle(day, now: .now, calendar: .current, locale: locale) }
    @ViewBuilder private func row(_ group: ApprovalHistoryGroup) -> some View {
        if let approval = group.representative {
            #if os(macOS)
                rowButton(group, approval)
                    .popover(isPresented: presented(group), arrowEdge: .leading) {
                        ApprovalHistoryDetailView(group: group).frame(width: 360) }
            #else
                rowButton(group, approval)
            #endif
        }
    }
    private func presented(_ group: ApprovalHistoryGroup) -> Binding<Bool> {
        Binding(get: { selected?.id == group.id }, set: { if !$0 { selected = nil } }) }
    private func rowButton(_ group: ApprovalHistoryGroup, _ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        let title = approvalListTitle(for: approval, locale: locale)
        return Button { selected = group } label: {
            HStack(alignment: .top, spacing: 10) {
                MaxRowIcon(icon: presentation.icon, glyphSize: MaxTheme.Spacing.smallIconSize,
                           columnWidth: 24)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        MaxTheme.verbatim(title, style: .body).lineLimit(1...2)
                            .truncationMode(.tail)
                        if let badge = group.badgeText { ApprovalHistoryBadge(text: badge) }
                    }
                    HStack(spacing: 6) {
                        ApprovalHistoryStatusMarkView(
                            mark: ApprovalHistoryStatusMark(status: approval.status),
                            color: presentation.statusDot)
                        MaxTheme.verbatim(secondaryLine(approval), style: .caption).lineLimit(1)
                            .truncationMode(.tail)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.vertical, 8).frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).maxPointerCursor()
        .accessibilityLabel(Text(verbatim:
            "\(title)\(group.badgeText.map { ", \($0)" } ?? ""), \(secondaryLine(approval))"))
        .accessibilityIdentifier("approval-history-row-\(approval.id)")
    }
    private func secondaryLine(_ approval: Approval) -> String {
        var parts = [statusWord(approval, locale),
                     approvalSourceText(for: approval, locale: locale)]
        if let date = approvalHistoryDate(approval) {
            parts.append(activityRowTimeText(date, calendar: .current, locale: locale)) }
        return parts.joined(separator: " · ") }
}
private func statusWord(_ approval: Approval, _ locale: Locale) -> String {
    let mark = ApprovalHistoryStatusMark(status: approval.status)
    return String(localized: LocalizedStringResource(
        String.LocalizationValue(mark.wordKey), table: mark.wordTable,
        locale: locale, bundle: .module)) }
private func undatedText(_ locale: Locale) -> String {
    String(localized: LocalizedStringResource(
        "Undated", table: "Approvals", locale: locale, bundle: .module)) }
/// The "×N" count on the soft state-glass capsule (task 873, slice 3):
/// the airy inactive wash with its hairline rim, never a flat fill. The
/// words keep `textPrimary`, because `textSecondary` on the blended
/// inactive wash dips under 4.5:1 on the light `background`.
private struct ApprovalHistoryBadge: View {
    let text: String
    var body: some View {
        MaxTheme.verbatim(text, style: .caption, color: .textPrimary)
            .padding(.horizontal, 6).padding(.vertical, 1)
            .maxStateGlassCapsule(active: false)
    }
}
private struct ApprovalHistoryStatusMarkView: View {
    let mark: ApprovalHistoryStatusMark
    let color: MaxTheme.ColorToken
    var body: some View {
        Group {
            switch mark.shape {
            case .filledCircle: Circle().fill(color.color)
            case .filledDiamond: Rectangle().fill(color.color)
                .rotationEffect(.degrees(45)).scaleEffect(0.85)
            case .dashedRing: Circle().stroke(
                color.color, style: StrokeStyle(lineWidth: 1.5, dash: [2, 2]))
            case .hollowCircle: Circle().stroke(color.color, lineWidth: 1.5)
            }
        }.frame(width: 8, height: 8).accessibilityHidden(true)
    }
}
/// One history row opened, with the card's detail rows and occurrence times.
private struct ApprovalHistoryDetailView: View {
    let group: ApprovalHistoryGroup
    @Environment(\.locale) private var locale
    var body: some View {
        if let approval = group.representative {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    MaxTheme.verbatim(approvalListTitle(for: approval, locale: locale),
                                      style: .rowTitle).fixedSize(horizontal: false, vertical: true)
                    if let badge = group.badgeText { ApprovalHistoryBadge(text: badge) }
                }
                HStack(spacing: 6) {
                    ApprovalHistoryStatusMarkView(mark: ApprovalHistoryStatusMark(
                        status: approval.status),
                        color: approvalRowPresentation(for: approval).statusDot)
                    MaxTheme.verbatim(statusLine(approval), style: .caption)
                }
                if let target = approvalTargetText(for: approval) {
                    MaxTheme.verbatim(target, style: .caption, color: .textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                MaxTheme.verbatim(approvalSourceText(for: approval, locale: locale),
                                  style: .caption)
                MaxTheme.verbatim(approvalCategoryLine(approval.categories, locale: locale),
                                  style: .caption)
                ApprovalDetailsView(
                    approvalID: approval.id, categories: approval.categories,
                    details: approval.details ?? [], fullText: approval.fullText ?? [])
                if group.count > 1 { occurrences }
            }
            .padding(20).frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityIdentifier("approval-history-detail")
        }
    }
    private var occurrences: some View { ScrollView {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(group.approvals) { approval in
                    MaxTheme.verbatim(occurrenceText(approval), style: .caption)
                        .accessibilityIdentifier("approval-history-occurrence-\(approval.id)")
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }.frame(maxHeight: 160) }
    private func statusLine(_ approval: Approval) -> String {
        let word = statusWord(approval, locale)
        guard let date = approvalHistoryDate(approval) else { return word }
        let time = relativeTimeText(date, now: .now, calendar: .current, locale: locale)
        return "\(word) · \(time)" }
    private func occurrenceText(_ approval: Approval) -> String {
        guard let date = approvalHistoryDate(approval) else { return undatedText(locale) }
        let day = activityDayTitle(date, now: .now, calendar: .current, locale: locale)
        return "\(day) \(activityRowTimeText(date, calendar: .current, locale: locale))" }
}
