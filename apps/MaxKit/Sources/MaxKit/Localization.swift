import Foundation

/// Builds a localized string resource that resolves from the MaxKit string catalog.
///
/// A plain string literal becomes a `LocalizedStringResource` for the main
/// bundle, so MaxKit code builds its resources through this helper instead:
/// the app bundle holds no MaxKit strings. App targets pass their literals
/// straight to `MaxTheme.text`, where the main bundle is the right one.
public func localized(_ key: String.LocalizationValue) -> LocalizedStringResource {
    LocalizedStringResource(key, bundle: .module)
}
