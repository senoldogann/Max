import OSLog
import SwiftUI

/// What About shows for Max on the Mac: its engine's version, or why there is
/// none to show.
public enum EngineVersion: Equatable, Sendable {
    case checking
    case version(String)
    case unavailable
}

private let aboutLogger = Logger(subsystem: "dev.senoldogan.max", category: "About")

/// Reads the engine's version through `client`. Without a client Max is not
/// running, which is a state rather than a failure; a client that cannot
/// answer logs the error and reads as unavailable too.
public func readEngineVersion(_ client: MaxClient?) async -> EngineVersion {
    guard let client else { return .unavailable }
    do {
        return .version(try await client.serverInfo().engineVersion)
    } catch {
        aboutLogger.warning(
            "Could not read the engine version: \(error.localizedDescription, privacy: .public)"
        )
        return .unavailable
    }
}

/// Which app's About screen this is: the iPhone's, or the Mac's own window.
public enum AboutSurface: Sendable {
    case phone
    case mac
}

/// Settings → About, the same screen on iPhone and Mac: the app's version and
/// build, then the version of the Max running on the Mac.
///
/// The phone stacks one grouped card above `groupedBackground`; the Mac uses
/// the grouped form every other Mac pane is built from. Values are verbatim,
/// never looked up in a catalog; a missing value reads "Unknown" and an
/// engine that does not answer reads "Not available" instead of a guess.
public struct AboutScreen: View {
    private let appVersion: AppVersion?
    private let surface: AboutSurface
    private let client: MaxClient?

    @State private var engineVersion: EngineVersion = .checking

    public init(appVersion: AppVersion?, surface: AboutSurface, client: MaxClient?) {
        self.appVersion = appVersion
        self.surface = surface
        self.client = client
    }

    public var body: some View {
        layout
            .task { engineVersion = await readEngineVersion(client) }
            // UI tests find the screen by this, independent of the language.
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("about-settings")
    }

    @ViewBuilder
    private var layout: some View {
        #if os(macOS)
            macLayout
        #else
            phoneLayout
        #endif
    }

    // MARK: - Phone

    #if os(iOS)
        private var phoneLayout: some View {
            ScrollView {
                SettingsCard {
                    row(localized("Version", table: "About"), value: versionText(appVersion?.version))
                    SettingsDivider()
                    row(localized("Build", table: "About"), value: versionText(appVersion?.build))
                    SettingsDivider()
                    row(engineLabel, value: engineText)
                }
                .padding(MaxTheme.Spacing.screenMargin)
            }
            .scrollIndicators(.hidden)
        }

        /// One value row: its name on the left, the value in `textSecondary`
        /// on the right. A value row pushes nothing, so it has no icon and no
        /// chevron.
        private func row(_ label: LocalizedStringResource, value: Text) -> some View {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                MaxTheme.text(label, style: .body)
                Spacer(minLength: 8)
                value
            }
            .settingsRowFrame()
            .accessibilityElement(children: .combine)
        }
    #endif

    // MARK: - Mac

    #if os(macOS)
        private var macLayout: some View {
            Form {
                Section {
                    LabeledContent {
                        versionText(appVersion?.version)
                    } label: {
                        MaxTheme.text(localized("Version", table: "About"), style: .body)
                    }
                    LabeledContent {
                        versionText(appVersion?.build)
                    } label: {
                        MaxTheme.text(localized("Build", table: "About"), style: .body)
                    }
                    LabeledContent {
                        engineText
                    } label: {
                        MaxTheme.text(engineLabel, style: .body)
                    }
                }
            }
            .formStyle(.grouped)
        }
    #endif

    // MARK: - Values

    /// The row's name for the engine: Max on the owner's Mac from the phone,
    /// and Max on this Mac in the Mac's own settings.
    private var engineLabel: LocalizedStringResource {
        switch surface {
        case .phone: return localized("Max on your Mac", table: "About")
        case .mac: return localized("Max on this Mac", table: "About")
        }
    }

    private var engineText: Text {
        switch engineVersion {
        case .checking:
            return MaxTheme.text(localized("Checking…", table: "Shared"), style: .body, color: .textSecondary)
        case .version(let version):
            return MaxTheme.verbatim(version, style: .body, color: .textSecondary)
        case .unavailable:
            return MaxTheme.text(localized("Not available", table: "About"), style: .body, color: .textSecondary)
        }
    }

    private func versionText(_ value: String?) -> Text {
        guard let value else {
            return MaxTheme.text(localized("Unknown", table: "Shared"), style: .body, color: .textSecondary)
        }
        return MaxTheme.verbatim(value, style: .body, color: .textSecondary)
    }
}
