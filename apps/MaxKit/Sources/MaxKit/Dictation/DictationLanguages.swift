import Foundation

/// One language the owner can dictate in, as the settings picker shows it.
public struct DictationLanguage: Identifiable, Hashable, Sendable {
    /// BCP 47: the form the stored setting holds and the recognizer takes.
    public let identifier: String
    /// The language in its own words, with its region: the owner recognises their
    /// language whatever the interface language.
    public let name: String

    public var id: String { identifier }

    public init(identifier: String, name: String) {
        self.identifier = identifier
        self.name = name
    }
}

/// The rows of the dictation language picker: one per locale the device supports, sorted
/// by identifier so the order never depends on the interface language.
///
/// The names are the languages' own, as iOS lists them, and carry the region: a device
/// offers several locales of one language ("English (United Kingdom)" beside "English
/// (United States)") and each has its own dictation model.
public func dictationLanguages(supported: [String]) -> [DictationLanguage] {
    let identifiers = Set(supported.map { Locale(identifier: $0).identifier(.bcp47) }).sorted()
    return identifiers.map { identifier in
        DictationLanguage(identifier: identifier, name: nativeLanguageName(of: identifier))
    }
}

/// The language's name in its own language. Foundation names every locale the Speech
/// framework reports; a string it cannot name shows as it is, rather than vanishing from
/// the list.
private func nativeLanguageName(of identifier: String) -> String {
    Locale(identifier: identifier).localizedString(forIdentifier: identifier) ?? identifier
}
