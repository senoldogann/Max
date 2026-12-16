import SwiftUI
import XCTest
@testable import MaxKit

/// The appearance settings value, its pure mapping to tokens, the swatch
/// contrast the design promises, and the store's persistence and migration.
final class AppearanceSettingsTests: XCTestCase {

    // MARK: - Defaults and mapping

    /// The defaults are the original look: system mode, ink, only the
    /// owner's messages in bubbles, the 80 pt avatar and no disc behind it.
    func testDefaultsAreTheOriginalLook() {
        let settings = AppearanceSettings()
        XCTAssertEqual(settings.mode, .system)
        XCTAssertEqual(settings.chatTheme, .ink)
        XCTAssertEqual(settings.messageBubbles, .onlyMine)
        XCTAssertEqual(settings.avatarSize, .medium)
        XCTAssertEqual(settings.avatarBackground, .system)

        let tokens = AppearanceTokens(settings: settings)
        // Ink is soft since task 682: pale grey bubble, primary text.
        XCTAssertEqual(tokens.userBubble, MaxTheme.ColorPair(light: "#EFEFF1", dark: "#2C2C2E"))
        XCTAssertEqual(tokens.onUserBubble, MaxTheme.ColorToken.textPrimary.pair)
        XCTAssertEqual(tokens.accent, MaxTheme.ColorToken.textPrimary.pair)
        XCTAssertEqual(tokens.messageBubbles, .onlyMine)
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

    /// A custom bubble color (task 906) drives the bubble in both
    /// appearances with contrast-picked text, while the accent stays
    /// the preset's; without one the preset drives everything.
    func testCustomBubbleColorMapsToTokens() {
        let yellow = AppearanceTokens(
            settings: AppearanceSettings(chatTheme: .blue, customBubbleColor: "#ffff00")
        )
        XCTAssertEqual(yellow.userBubble, MaxTheme.ColorPair(light: "#FFFF00", dark: "#FFFF00"))
        XCTAssertEqual(yellow.onUserBubble, MaxTheme.ColorPair(light: "#000000", dark: "#000000"))
        XCTAssertEqual(yellow.accent, MaxTheme.ChatSwatch.blue.accent)

        let navy = AppearanceTokens(
            settings: AppearanceSettings(customBubbleColor: "#102040")
        )
        XCTAssertEqual(navy.onUserBubble, MaxTheme.ColorPair(light: "#FFFFFF", dark: "#FFFFFF"))
        XCTAssertGreaterThanOrEqual(
            MaxContrast.ratio(navy.onUserBubble.light, navy.userBubble.light), 4.5
        )

        XCTAssertNil(AppearanceSettings().customBubbleColor)
        XCTAssertNil(
            AppearanceSettings(customBubbleColor: "plaid").customBubbleColor,
            "a malformed color is dropped, not stored"
        )
        XCTAssertEqual(yellow.customBubbleColor, "#FFFF00")
        XCTAssertNil(AppearanceTokens.default.customBubbleColor)
    }

    /// Custom bubble colors stay out of the never-evicting color cache
    /// (task 920, dot's review of #1069); a preset's dynamic pair is cached.
    func testCustomBubbleColorsStayOutOfTheColorCache() {
        for hex in ["#767676", "#12AB34", "#7C3AED", "#B45309", "#0F766E"] {
            let tokens = AppearanceTokens(settings: AppearanceSettings(customBubbleColor: hex))
            _ = Color(pair: tokens.userBubble)
            _ = Color(pair: tokens.onUserBubble)
            XCTAssertFalse(themeColorCacheContains(tokens.userBubble), hex)
            XCTAssertFalse(themeColorCacheContains(tokens.onUserBubble), hex)
        }
        let preset = MaxTheme.ChatSwatch.blue.bubble
        _ = Color(pair: preset)
        XCTAssertTrue(themeColorCacheContains(preset))
    }

    // MARK: - Coding

    func testSettingsRoundTripThroughJSON() throws {
        let settings = AppearanceSettings(
            mode: .dark, chatTheme: .violet, customBubbleColor: "#12AB34",
            messageBubbles: .all,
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
        XCTAssertEqual(future.messageBubbles, .onlyMine)
        XCTAssertEqual(future.avatarSize, .medium)
        XCTAssertEqual(future.avatarBackground, .system)
    }

    /// The message bubble style (task 805): each style's two sides, the
    /// tokens carrying the choice, and a stored value from before the
    /// field existed decoding as the default while its other fields
    /// survive; an unknown style falls back the same way.
    func testMessageBubbleStyleDefaultsAndMigration() throws {
        XCTAssertEqual(MessageBubbleStyle.allCases, [.onlyMine, .all, .none])
        XCTAssertTrue(MessageBubbleStyle.onlyMine.drawsBubble(isOwner: true))
        XCTAssertFalse(MessageBubbleStyle.onlyMine.drawsBubble(isOwner: false))
        XCTAssertTrue(MessageBubbleStyle.all.drawsBubble(isOwner: true))
        XCTAssertTrue(MessageBubbleStyle.all.drawsBubble(isOwner: false))
        XCTAssertFalse(MessageBubbleStyle.none.drawsBubble(isOwner: true))
        XCTAssertFalse(MessageBubbleStyle.none.drawsBubble(isOwner: false))
        for style in MessageBubbleStyle.allCases {
            let tokens = AppearanceTokens(
                settings: AppearanceSettings(messageBubbles: style)
            )
            XCTAssertEqual(tokens.messageBubbles, style, "\(style)")
        }

        let before = try JSONDecoder().decode(
            AppearanceSettings.self,
            from: Data(
                #"{"mode":"dark","chatTheme":"teal","avatarSize":"large","avatarBackground":"rose"}"#
                    .utf8
            )
        )
        XCTAssertEqual(before.messageBubbles, .onlyMine)
        XCTAssertEqual(before.mode, .dark)
        XCTAssertEqual(before.chatTheme, .teal)
        XCTAssertEqual(before.avatarSize, .large)
        XCTAssertEqual(before.avatarBackground, .swatch(.rose))

        let unknown = try JSONDecoder().decode(
            AppearanceSettings.self,
            from: Data(#"{"messageBubbles":"striped"}"#.utf8)
        )
        XCTAssertEqual(unknown.messageBubbles, .onlyMine)

        // A custom color from before the field existed is nil, and a
        // malformed stored one drops to nil instead of failing the load.
        XCTAssertNil(before.customBubbleColor)
        let malformed = try JSONDecoder().decode(
            AppearanceSettings.self,
            from: Data(#"{"customBubbleColor":"plaid","chatTheme":"teal"}"#.utf8)
        )
        XCTAssertNil(malformed.customBubbleColor)
        XCTAssertEqual(malformed.chatTheme, .teal)
    }

    // MARK: - Store

    /// The JSON is the one stored copy: a change persists there, and the
    /// mode-only key of older builds is never written again.
    @MainActor
    func testStorePersistsChangesAsJSONOnly() throws {
        let defaults = try makeDefaults()
        let store = AppearanceSettingsStore(defaults: defaults, arguments: [])
        store.settings.chatTheme = .teal
        store.settings.messageBubbles = .none
        store.settings.avatarSize = .large
        store.settings.avatarBackground = .swatch(.rose)
        store.settings.mode = .light

        let reloaded = AppearanceSettingsStore(defaults: defaults, arguments: [])
        XCTAssertEqual(reloaded.settings, store.settings)
        XCTAssertEqual(reloaded.tokens.userBubble, MaxTheme.ChatSwatch.teal.bubble)
        XCTAssertEqual(try storedSettings(defaults), store.settings)
        XCTAssertNil(
            defaults.string(forKey: AppearanceSettingsStore.legacyModeKey),
            "the mode-only key is not written once the JSON exists"
        )
    }

    /// A picked bubble color (task 906) persists in the JSON and drives the
    /// bubble after a reload, while the accent stays the preset's. Found by
    /// the merge queue: the store test above expected the preset bubble
    /// while also setting a custom color.
    @MainActor
    func testStorePersistsCustomBubbleColor() throws {
        let defaults = try makeDefaults()
        let store = AppearanceSettingsStore(defaults: defaults, arguments: [])
        store.settings.chatTheme = .teal
        store.settings.customBubbleColor = "#12AB34"

        let reloaded = AppearanceSettingsStore(defaults: defaults, arguments: [])
        XCTAssertEqual(reloaded.settings.customBubbleColor, "#12AB34")
        XCTAssertEqual(
            reloaded.tokens.userBubble, MaxTheme.ColorPair(light: "#12AB34", dark: "#12AB34")
        )
        XCTAssertEqual(reloaded.tokens.accent, MaxTheme.ChatSwatch.teal.accent)
        XCTAssertEqual(try storedSettings(defaults), store.settings)
    }

    /// Only the mode-only key: it becomes the mode, everything else
    /// defaults, and the JSON takes over from there without that key ever
    /// growing a new value.
    @MainActor
    func testStoreMigratesTheModeOnlyKeyAndNeverWritesIt() throws {
        let defaults = try makeDefaults()
        defaults.set("dark", forKey: AppearanceSettingsStore.legacyModeKey)

        let store = AppearanceSettingsStore(defaults: defaults, arguments: [])
        XCTAssertEqual(store.settings.mode, .dark)
        XCTAssertEqual(store.settings.chatTheme, .ink)
        XCTAssertEqual(store.settings.avatarSize, .medium)
        XCTAssertEqual(store.settings.avatarBackground, .system)

        store.settings.chatTheme = .teal
        XCTAssertEqual(try storedSettings(defaults).mode, .dark)
        store.settings.mode = .light
        XCTAssertEqual(
            defaults.string(forKey: AppearanceSettingsStore.legacyModeKey), "dark",
            "the mode-only key is read for the migration and never written again"
        )
        XCTAssertEqual(try storedSettings(defaults).mode, .light)
    }

    /// With both stored, the JSON wins and the mode-only key is untouched.
    @MainActor
    func testStoredJSONWinsOverTheModeOnlyKey() throws {
        let defaults = try makeDefaults()
        let json = AppearanceSettings(mode: .light, chatTheme: .rose)
        defaults.set(try JSONEncoder().encode(json), forKey: AppearanceSettingsStore.defaultsKey)
        defaults.set("dark", forKey: AppearanceSettingsStore.legacyModeKey)

        let store = AppearanceSettingsStore(defaults: defaults, arguments: [])
        XCTAssertEqual(store.settings, json)

        store.settings.chatTheme = .teal
        XCTAssertEqual(try storedSettings(defaults).mode, .light)
        XCTAssertEqual(
            defaults.string(forKey: AppearanceSettingsStore.legacyModeKey), "dark"
        )
    }

    /// A `-appearance` argument pins the mode for that launch over the
    /// stored JSON, and the next launch is back on the stored mode.
    @MainActor
    func testLaunchArgumentOverridesTheStoredModeForOneLaunch() throws {
        let defaults = try makeDefaults()
        let json = AppearanceSettings(mode: .light, chatTheme: .rose)
        defaults.set(try JSONEncoder().encode(json), forKey: AppearanceSettingsStore.defaultsKey)

        let store = AppearanceSettingsStore(
            defaults: defaults, arguments: ["-appearance", "dark"]
        )
        XCTAssertEqual(store.settings.mode, .dark)
        XCTAssertEqual(store.settings.chatTheme, .rose)

        store.settings.chatTheme = .teal
        let stored = try storedSettings(defaults)
        XCTAssertEqual(stored.mode, .light, "the launch argument is never persisted")
        XCTAssertEqual(stored.chatTheme, .teal)

        XCTAssertEqual(
            AppearanceSettingsStore(defaults: defaults, arguments: []).settings.mode, .light
        )
    }

    /// Without stored settings the argument still pins the mode, and a
    /// change writes the stored mode, which is the default one.
    @MainActor
    func testLaunchArgumentWithoutStoredSettingsPinsTheModeOnly() throws {
        let defaults = try makeDefaults()
        let store = AppearanceSettingsStore(
            defaults: defaults, arguments: ["-appearance", "dark"]
        )
        XCTAssertEqual(store.settings.mode, .dark)
        XCTAssertEqual(store.settings.chatTheme, .ink)
        XCTAssertNil(defaults.data(forKey: AppearanceSettingsStore.defaultsKey))
        XCTAssertNil(defaults.string(forKey: AppearanceSettingsStore.legacyModeKey))

        store.settings.avatarSize = .large
        let stored = try storedSettings(defaults)
        XCTAssertEqual(stored.mode, .system, "the launch argument is never persisted")
        XCTAssertEqual(stored.avatarSize, .large)
    }

    /// Picking a mode in Settings ends the argument's say: that pick is the
    /// one storage keeps.
    @MainActor
    func testPickingAModeEndsTheLaunchArgumentsSay() throws {
        let defaults = try makeDefaults()
        let store = AppearanceSettingsStore(
            defaults: defaults, arguments: ["-appearance", "dark"]
        )
        store.settings.mode = .light
        XCTAssertEqual(try storedSettings(defaults).mode, .light)
        XCTAssertNil(defaults.string(forKey: AppearanceSettingsStore.legacyModeKey))
    }

    /// The argument is the pair `-appearance <mode>`; a missing or unknown
    /// value pins nothing.
    @MainActor
    func testLaunchArgumentParsing() {
        XCTAssertEqual(
            AppearanceSettingsStore.launchMode(in: ["Max", "-appearance", "dark", "-x"]),
            .dark
        )
        XCTAssertNil(AppearanceSettingsStore.launchMode(in: ["Max", "-appearance"]))
        XCTAssertNil(AppearanceSettingsStore.launchMode(in: ["Max", "-appearance", "sepia"]))
        XCTAssertNil(AppearanceSettingsStore.launchMode(in: ["-AppleLocale", "tr_TR"]))
    }

    /// An unknown legacy value and unreadable JSON both fall back safely.
    @MainActor
    func testStoreFallsBackOnUnknownStoredValues() throws {
        let defaults = try makeDefaults()
        defaults.set("sepia", forKey: AppearanceSettingsStore.legacyModeKey)
        XCTAssertEqual(
            AppearanceSettingsStore(defaults: defaults, arguments: []).settings,
            AppearanceSettings()
        )

        defaults.set(Data("not json".utf8), forKey: AppearanceSettingsStore.defaultsKey)
        defaults.set("light", forKey: AppearanceSettingsStore.legacyModeKey)
        XCTAssertEqual(
            AppearanceSettingsStore(defaults: defaults, arguments: []).settings.mode, .light
        )
    }

    /// The settings the defaults hold as JSON.
    @MainActor
    private func storedSettings(_ defaults: UserDefaults) throws -> AppearanceSettings {
        let data = try XCTUnwrap(defaults.data(forKey: AppearanceSettingsStore.defaultsKey))
        return try JSONDecoder().decode(AppearanceSettings.self, from: data)
    }

    /// A throwaway defaults suite, removed when the test ends.
    private func makeDefaults() throws -> UserDefaults {
        let suite = "AppearanceSettingsTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite) }
        return defaults
    }
}
