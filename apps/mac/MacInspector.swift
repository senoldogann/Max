import MaxKit
import SwiftUI

/// The chat's inspector: the segmented bar that picks a panel, then that
/// panel, all on the window background so the three read as one place.
///
/// The bar replaces the toolbar's per-panel buttons; the toolbar keeps one
/// toggle for the whole inspector.
struct MacInspector: View {
    @Binding var panel: InspectorPanel
    /// A hidden inspector keeps its content alive, so the live panel exists
    /// only while shown: closing must stop both streams.
    let isShown: Bool
    let live: LiveViewModel
    let desktop: DesktopLiveViewModel
    let client: MaxClient
    let approvalsSession: ApprovalsSession?
    let chatSession: ChatSession
    let highlightedApprovalID: String?

    var body: some View {
        VStack(spacing: 0) {
            // The mascot heads the panel while it is open (task 537); the
            // chat column has none at that moment, so there is always one.
            MacMascot(session: chatSession, placement: .inspector)
                .padding(.top, 8)
                .padding(.bottom, 4)
            MacInspectorSegments(selection: $panel)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 12)
                .padding(.bottom, 12)
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .background(MaxTheme.ColorToken.background.color)
    }

    @ViewBuilder
    private var content: some View {
        switch panel {
        case .live:
            if isShown {
                LivePanelView(browser: live, desktop: desktop, choice: .browser)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.bottom, MaxTheme.Spacing.screenMargin)
            }
        case .memory:
            MemoryInspector(client: client)
        case .approvals:
            if let approvalsSession {
                ApprovalsInspector(
                    session: approvalsSession,
                    chatSession: chatSession,
                    highlightedApprovalID: highlightedApprovalID
                )
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }
}

/// The inspector's icon segments in a capsule, the Mac form of the iPhone
/// profile's bar: the selected segment on a `surfaceMuted` capsule, the
/// others in `textSecondary`, each with its name as a tooltip.
struct MacInspectorSegments: View {
    @Binding var selection: InspectorPanel

    var body: some View {
        HStack(spacing: 2) {
            ForEach(InspectorPanel.allCases) { panel in
                segment(panel)
            }
        }
        .padding(3)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            // On the Mac the outline's capsule takes every click inside it,
            // so without this no segment could be picked.
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }

    private func segment(_ panel: InspectorPanel) -> some View {
        let isSelected = selection == panel
        return Button {
            selection = panel
        } label: {
            panel.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 18, height: 18)
                .foregroundStyle(
                    isSelected
                        ? MaxTheme.ColorToken.textPrimary.color
                        : MaxTheme.ColorToken.textSecondary.color
                )
                .frame(maxWidth: .infinity)
                .frame(height: 28)
                .background {
                    if isSelected {
                        Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(panel.title)
        .accessibilityLabel(panel.title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("inspector-segment-\(panel.rawValue)")
    }
}
