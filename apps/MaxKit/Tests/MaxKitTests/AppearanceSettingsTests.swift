import XCTest
@testable import MaxKit

/// The appearance settings value, its pure mapping to tokens, the swatch
/// contrast the design promises, and the store's persistence and migration.
final class AppearanceSettingsTests: XCTestCase {

    // MARK: - Defaults and mapping

    /// The defaults are the original look: system mode, ink, the 80 pt
    /// avatar and no disc behind it.
    func testDefaultsAreTheOriginalLook() {
        let settings = AppearanceSettings()
        XCTAssertEqual(settings.mode, .system)
        XCTAssertEqual(settings.chatTheme, .ink)
        XCTAssertEqual(settings.avatarSize, .medium)
        XCTAssertEqual(settings.avatarBackground, .system)

        let tokens = AppearanceTokens(settings: settings)
        XCTAssertEqual(tokens.userBubble, MaxTheme.ColorToken.userBubble.pair)
        XCTAssertEqual(tokens.onUserBubble, MaxTheme.ColorToken.background.pair)
        XCTAssertEqual(tokens.accent, MaxTheme.ColorToken.textPrimary.pair)
        XCTAssertEqual(tokens.avatarDiameter, MaxTheme.Spacing.avatarSize)
        XCTAssertNil(tokens.avatarBackground)
        XCTAssertEqual(tokens, AppearanceTokens.default)
    }

    /// Each swatch drives the bubble, its text, the accent and its glyph.
    func testEverySwatchMapsToItsTokens() {
        for swatch in MaxTheme.ChatSwatch.allCases {
            let tokens = AppearanceTokens(settings: AppearanceSettings(chatTheme: swatch))
            XCTAssertEqual(tokens.userBubble, swatch.bubble, "\(swatch)")
            XCTAssertEqual(tokens.onUserBubble, swatch.onBubble, "\(swatch)")
            XCTAssertEqual(tokens.accent, swatch.accent, "\(swatch)")
            XCTAssertEqual(tokens.onAccent, swatch.onAccent, "\(swatch)")
        }
        XCTAssertEqual(
            MaxTheme.ChatSwatch.allCases,
            [.ink, .blue, .violet, .teal, .green, .rose, .amber]
        )
    }

    /// The avatar sizes, smallest to largest, around the original 80 pt.
    func testAvatarSizes() {
        XCTAssertEqual(AvatarSizeChoice.allCases, [.small, .medium, .large, .extraLarge])
        XCTAssertEqual(AvatarSizeChoice.allCases.map(\.diameter), [56, 80, 96, 112])
        for size in AvatarSizeChoice.allCases {
            let tokens = AppearanceTokens(settings: AppearanceSettings(avatarSize: size))
            XCTAssertEqual(tokens.avatarDiameter, size.diameter)
        }
    }

    /// System means no disc; a swatch paints the disc in its bubble color,
    /// independently of the chat theme.
    func testAvatarBackgroundMapping() {
        let system = AppearanceTokens(settings: AppearanceSettings())
        XCTAssertNil(system.avatarBackground)

        for swatch in MaxTheme.ChatSwatch.allCases {
            let settings = AppearanceSettings(
                chatTheme: .ink, avatarBackground: .swatch(swatch)
            )
            XCTAssertEqual(
                AppearanceTokens(settings: settings).avatarBackground, swatch.bubble,
                "\(swatch)"
            )
        }
        XCTAssertEqual(
            AvatarBackgroundChoice.allCases,
            [.system] + MaxTheme.ChatSwatch.allCases.map { .swatch($0) }
        )
        XCTAssertEqual(AvatarBackgroundChoice(rawValue: "system"), .system)
        XCTAssertEqual(AvatarBackgroundChoice(rawValue: "teal"), .swatch(.teal))
        XCTAssertNil(AvatarBackgroundChoice(rawValue: "sepia"))
    }

    // MARK: - Contrast

    /// Every swatch clears 4.5:1 for the bubble text, for the accent on
    /// the screen background (links, selection) and for the glyph on the
    /// accent (the send arrow), in light and dark alike.
    func testEverySwatchClearsContrastInBothAppearances() {
        let background = MaxTheme.ColorToken.background.pair
        for swatch in MaxTheme.ChatSwatch.allCases {
            for (side, bubble, onBubble, accent, onAccent, ground) in [
                ("light", swatch.bubble.light, swatch.onBubble.light,
                 swatch.accent.light, swatch.onAccent.light, background.light),
                ("dark", swatch.bubble.dark, swatch.onBubble.dark,
                 swatch.accent.dark, swatch.onAccent.dark, background.dark),
            ] {
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(onBubble, bubble), 4.5,
                    "\(swatch) \(side) bubble text"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(accent, ground), 4.5,
                    "\(swatch) \(side) accent on background"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(onAccent, accent), 4.5,
                    "\(swatch) \(side) glyph on accent"
                )
            }
        }
    }

    /// The contrast math itself: black on white is 21:1, a color on
    /// itself is 1:1, and the ratio does not depend on the order.
    func testContrastRatioBasics() {
        XCTAssertEqual(MaxContrast.ratio("#000000", "#FFFFFF"), 21, accuracy: 0.01)
        XCTAssertEqual(MaxContrast.ratio("#2F6FDE", "#2F6FDE"), 1, accuracy: 0.001)
        XCTAssertEqual(
            MaxContrast.ratio("#111111", "#FAFAFA"),
            MaxContrast.ratio("#FAFAFA", "#111111"),
            accuracy: 0.001
        )
    }

    // MARK: - Coding

    func testSettingsRoundTripThroughJSON() throws {
        let settings = AppearanceSettings(
            mode: .dark, chatTheme: .violet,
            avatarSize: .extraLarge, avatarBackground: .swatch(.amber)
        )
        let data = try JSONEncoder().encode(settings)
        XCTAssertEqual(
            try JSONDecoder().decode(AppearanceSettings.self, from: data), settings
        )
    }

    /// Missing and unknown fields decode to their defaults, so a value
    /// from a newer build still loads.
    func testDecodingToleratesMissingAndUnknownFields() throws {
        let empty = try JSONDecoder().decode(
            AppearanceSettings.self, from: Data("{}".utf8)
        )
        XCTAssertEqual(empty, AppearanceSettings())

        let future = try JSONDecoder().decode(
            AppearanceSettings.self,
            from: Data(
                #"{"mode":"dark","chatTheme":"sepia","avatarSize":"huge","avatarBackground":"plaid"}"#
                    .utf8
            )
        )
        XCTAssertEqual(future.mode, .dark)
        XCTAssertEqual(future.chatTheme, .ink)
        XCTAssertEqual(future.avatarSize, .medium)
        XCTAssertEqual(future.avatarBackground, .system)
    }

    // MARK: - Store

    /// A change persists, and a fresh store on the same defaults reads it.
    @MainActor
    func testStorePersistsChanges() throws {
        let defaults = try makeDefaults()
        let store = AppearanceSettingsStore(defaults: defaults)
        store.settings.chatTheme = .teal
        store.settings.avatarSize = .large
        store.settings.avatarBackground = .swatch(.rose)
        store.settings.mode = .light

        let reloaded = AppearanceSettingsStore(defaults: defaults)
        XCTAssertEqual(reloaded.settings, store.settings)
        XCTAssertEqual(reloaded.tokens.userBubble, MaxTheme.ChatSwatch.teal.bubble)
        // The legacy mode key is written back for older builds.
        XCTAssertEqual(
            defaults.string(forKey: AppearanceSettingsStore.legacyModeKey), "light"
        )
    }

    /// With no settings JSON yet, the legacy mode-only value becomes the
    /// mode and everything else defaults.
    @MainActor
    func testStoreMigratesLegacyMode() throws {
        let defaults = try makeDefaults()
        defaults.set("dark", forKey: AppearanceSettingsStore.legacyModeKey)

        let store = AppearanceSettingsStore(defaults: defaults)
        XCTAssertEqual(store.settings.mode, .dark)
        XCTAssertEqual(store.settings.chatTheme, .ink)
        XCTAssertEqual(store.settings.avatarSize, .medium)
        XCTAssertEqual(store.settings.avatarBackground, .system)
    }

    /// An unknown legacy value and unreadable JSON both fall back safely.
    @MainActor
    func testStoreFallsBackOnUnknownStoredValues() throws {
        let defaults = try makeDefaults()
        defaults.set("sepia", forKey: AppearanceSettingsStore.legacyModeKey)
        XCTAssertEqual(
            AppearanceSettingsStore(defaults: defaults).settings, AppearanceSettings()
        )

        defaults.set(Data("not json".utf8), forKey: AppearanceSettingsStore.defaultsKey)
        defaults.set("light", forKey: AppearanceSettingsStore.legacyModeKey)
        XCTAssertEqual(
            AppearanceSettingsStore(defaults: defaults).settings.mode, .light
        )
    }

    /// A throwaway defaults suite, removed when the test ends.
    private func makeDefaults() throws -> UserDefaults {
        let suite = "AppearanceSettingsTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite) }
        return defaults
    }
}
