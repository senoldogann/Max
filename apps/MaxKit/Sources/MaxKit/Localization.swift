import Foundation

/// Builds a localized string resource that resolves from one of MaxKit's string tables.
///
/// A plain string literal becomes a `LocalizedStringResource` for the main
/// bundle, so MaxKit code builds its resources through this helper instead:
/// the app bundle holds no MaxKit strings. App targets pass their literals
/// straight to `MaxTheme.text`, where the main bundle is the right one.
///
/// MaxKit's strings live in one table per feature (`Resources/<Table>.xcstrings`,
/// e.g. `Chat`, `Schedules`), and words several features use in `Shared`, so
/// parallel changes to different features touch different files (task 647).
/// The table is required: a key looked up in the wrong table falls back to the
/// English key without any warning.
public func localized(_ key: String.LocalizationValue, table: String) -> LocalizedStringResource {
    LocalizedStringResource(key, table: table, bundle: .module)
}

/// The language the app's interface is in, from the bundle's own localizations: one of the
/// languages the app ships, not the device's language list.
public func appInterfaceLocale(bundle: Bundle) -> Locale {
    Locale(identifier: bundle.preferredLocalizations.first ?? "en")
}
