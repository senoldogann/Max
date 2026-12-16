import MaxKit
import SwiftUI

/// What the settings card's panes read, owned by the app and handed to
/// the main window so Settings can float over it (`docs/mac-design.md`
/// step 7) instead of living in its own `Settings` scene window.
struct MacSettingsDependencies {
    let onboarding: OnboardingSession
    let agent: AgentRegistration
    let loginItem: LoginItemRegistration
    let engineInstall: EngineInstallSession
    let reportCenter: MacReportCenter
    let quickAsk: QuickAskController
    let ownerErase: OwnerEraseSignal
    /// The app's one share drain; the erase clears its inbox (task 673).
    let shareDrain: ShareDrainCoordinator
}

/// Settings as a centered modal card over the dimmed window: ~940×700 pt,
/// radius `Radius.modal`, on `surface` with the modal shadow. `Esc`, the
/// close `x` and a click on the scrim close it; `⌘,` and the rail's
/// settings icon open it (the app menu and `MacRail`).
///
/// The card sits inside the main window, so the appearance choice
/// recolors it with the rail and the column behind it; nothing here pins
/// a color scheme of its own (task 217: Light back to System must hand
/// every window back to macOS, which `MacAppearance` does at app level).
struct MacSettingsCard: View {
    let dependencies: MacSettingsDependencies
    let onClose: () -> Void

    var body: some View {
        ZStack {
            Color.black.opacity(MaxTheme.Shadow.modalScrimOpacity)
                .ignoresSafeArea()
                .onTapGesture(perform: onClose)
                .maxPointerCursor()
                .accessibilityLabel(Text("Close settings"))
                .accessibilityIdentifier("settings-scrim")
            MacSettingsView(
                onboarding: dependencies.onboarding, agent: dependencies.agent,
                loginItem: dependencies.loginItem, engineInstall: dependencies.engineInstall,
                reportCenter: dependencies.reportCenter, quickAsk: dependencies.quickAsk,
                ownerErase: dependencies.ownerErase, shareDrain: dependencies.shareDrain
            )
            .frame(maxWidth: 940, maxHeight: 700)
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.modal, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.modal, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .overlay(alignment: .topTrailing) { closeButton }
            .shadow(
                color: .black.opacity(MaxTheme.Shadow.modalOpacity),
                radius: MaxTheme.Shadow.modalRadius, y: MaxTheme.Shadow.modalY
            )
            .padding(24)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("settings-card")
            // `Esc` closes the card, wherever focus sits in it.
            Button("") { onClose() }
                .keyboardShortcut(.cancelAction)
                .frame(width: 0, height: 0)
                .opacity(0)
                .accessibilityHidden(true)
        }
        .transition(.opacity)
    }

    private var closeButton: some View {
        Button(action: onClose) {
            MaxIcon.close.view(size: 16)
                .frame(width: 28, height: 28)
                .accessibilityHidden(true)
        }
        .buttonStyle(MaxIconButtonStyle.quiet)
        .padding(12)
        .help(Text("Close settings"))
        .accessibilityLabel(Text("Close settings"))
        .accessibilityIdentifier("settings-close")
    }
}

/// The card's section list, split out of `MacSettingsView.swift` so
/// each file stays under the size rule.
extension MacSettingsView {

    /// The card's left list: outline icon and label rows, the selected
    /// one on a soft `surfaceMuted` fill, the version pinned at the foot.
    var sectionList: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(
                        MacSettingsPane.mirrored(
                            engineFeatures: engineFeatures, supportsSkills: supportsSkills
                        )
                    ) { pane in
                        sectionRow(pane)
                    }
                    Divider()
                        .padding(.vertical, 8)
                    ForEach(MacSettingsPane.macOnly) { pane in
                        sectionRow(pane)
                    }
                }
                .padding(12)
            }
            .scrollIndicators(.hidden)
            Divider()
            MaxTheme.verbatim(versionLine, style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 22)
                .padding(.vertical, 12)
        }
    }

    var versionLine: String {
        let version =
            Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        return version.map { "Max \($0)" } ?? "Max"
    }

    func sectionRow(_ pane: MacSettingsPane) -> some View {
        Button {
            selection = pane
        } label: {
            HStack(spacing: 10) {
                pane.icon.view(size: 20)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(pane.title, style: .body)
                Spacer(minLength: 0)
            }
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background {
                if pane == selection {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(MaxTheme.ColorToken.surfaceMuted.color)
                }
            }
            .contentShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityLabel(pane.title)
        .accessibilityAddTraits(pane == selection ? .isSelected : [])
        .accessibilityIdentifier("settings-section-\(pane.rawValue)")
    }
}

struct ApprovalSettingsRoute: ViewModifier {
    @Binding var presented: Bool
    @SceneStorage("macSettingsPane") private var pane = MacSettingsPane.devices.rawValue

    func body(content: Content) -> some View {
        content.environment(\.openApprovalPermissions, {
            pane = MacSettingsPane.permissions.rawValue
            presented = true
        })
    }
}
