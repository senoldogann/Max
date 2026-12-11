import SwiftUI
import MaxKit

/// Settings: Appearance. One `surface` card of 60 pt rows, System, Light
/// and Dark, with a trailing check on the current choice.
///
/// The choice is stored by raw value and applied by the app root, so
/// picking a row recolors the whole app, this sheet included.
struct AppearanceSettingsView: View {

    @AppStorage("appearance") private var appearance: AppearanceChoice = .system

    var body: some View {
        ScrollView {
            card
                .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
        .settingsHeader(
            title: String(localized: "Appearance"),
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
    }

    private var card: some View {
        VStack(spacing: 0) {
            ForEach(AppearanceChoice.allCases, id: \.self) { choice in
                row(choice)
                if choice != AppearanceChoice.allCases.last {
                    RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
                }
            }
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private func row(_ choice: AppearanceChoice) -> some View {
        Button {
            appearance = choice
        } label: {
            HStack(spacing: 12) {
                choice.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                MaxTheme.verbatim(choice.title, style: .body)
                Spacer(minLength: 8)
                if choice == appearance {
                    MaxIcon.check.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 20, height: 20)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .accessibilityHidden(true)
                }
            }
            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(choice.title)
        .accessibilityAddTraits(choice == appearance ? .isSelected : [])
    }
}
