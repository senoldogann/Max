import Foundation

/// One gradient stop of an Identity, Soul or Memory card: a design token and where it sits along the gradient.
public struct MemoryCardStop: Equatable, Sendable {
    public let token: MaxTheme.ColorToken
    public let location: Double

    public init(token: MaxTheme.ColorToken, location: Double) {
        self.token = token
        self.location = location
    }
}

/// What decides a card's look apart from its text: the gradient stops, top-leading to bottom-trailing,
/// and the seed that keeps its grain stable between redraws.
public struct MemoryCardPalette: Equatable, Sendable {
    public let stops: [MemoryCardStop]
    public let grainSeed: UInt64
}

/// The card palette for a document: slate for Identity, a dusty rose for Soul, an olive green for
/// Memory. Every stop is a design token, so white `cardText` clears 4.5:1 on it in both
/// appearances. An unknown file from a newer engine reuses the Identity slate, so its card still
/// renders instead of failing.
public func memoryCardPalette(for file: MemoryDocumentFile) -> MemoryCardPalette {
    switch file {
    case .identity, .unknown:
        return MemoryCardPalette(
            stops: [
                MemoryCardStop(token: .identityCardStart, location: 0),
                MemoryCardStop(token: .identityCardMiddle, location: 0.5),
                MemoryCardStop(token: .identityCardEnd, location: 1),
            ],
            grainSeed: 0x2545F4914F6CDD1D
        )
    case .soul:
        return MemoryCardPalette(
            stops: [
                MemoryCardStop(token: .soulCardStart, location: 0),
                MemoryCardStop(token: .soulCardMiddle, location: 0.5),
                MemoryCardStop(token: .soulCardEnd, location: 1),
            ],
            grainSeed: 0x9E3779B97F4A7C15
        )
    case .memory, .unknown:
        return MemoryCardPalette(
            stops: [
                MemoryCardStop(token: .memoryCardStart, location: 0),
                MemoryCardStop(token: .memoryCardMiddle, location: 0.55),
                MemoryCardStop(token: .memoryCardEnd, location: 1),
            ],
            grainSeed: 0xC2B2AE3D27D4EB4F
        )
    }
}

/// The card's accessibility identifier, so UI tests find a card by which
/// document it is, never by its visible (localized) words.
public func memoryCardAccessibilityIdentifier(for file: MemoryDocumentFile) -> String {
    "memory-card-\(file.rawValue)"
}

/// The glyph in a card's corner: a fingerprint for the identity, a heart for who Max is, a speech
/// bubble for what Max knows.
public func memoryCardIcon(for file: MemoryDocumentFile) -> MaxIcon {
    switch file {
    case .identity, .unknown: return .fingerprint
    case .soul: return .heartFilled
    case .memory: return .chatFilled
    case .unknown: return .fileText
    }
}

/// How opaque a card's subtitle and date are. Full `cardText`: at the 0.85 the
/// iPhone cards once used, the lightest stops (`soulCardEnd`, `memoryCardEnd`)
/// drop the small meta text to about 3.9:1, under the 4.5:1 the title clears.
public let memoryCardMetaOpacity: Double = 1

/// The line under a card's title.
public func memoryCardSubtitle(for file: MemoryDocumentFile, locale: Locale) -> String {
    let key: String.LocalizationValue
    switch file {
    case .identity, .unknown: key = "Name and character"
    case .soul: key = "Who Max is"
    case .memory: key = "What Max knows"
    case .unknown: key = "Memory file"
    }
    return String(localized: LocalizedStringResource(key, locale: locale, bundle: .module))
}

/// What VoiceOver reads for a card: the title, then the document's first line
/// (or why it could not load), then when it was updated. One builder, so the
/// iPhone profile and the Mac inspector speak the same card.
public func memoryCardAccessibilityText(
    file: MemoryDocumentFile, content: String?, issue: String?, updatedAt: String?,
    now: Date, calendar: Calendar, locale: Locale
) -> String {
    var parts = [file.title]
    if let content {
        parts.append(memoryFirstLine(content: content))
    } else if let issue {
        parts.append(issue)
    }
    if let updatedAt,
        let updated = memoryUpdatedText(
            updatedAt: updatedAt, now: now, calendar: calendar, locale: locale)
    {
        parts.append(updated)
    }
    // A part that already ends a sentence must not read as "words.. Updated".
    let joined = parts.dropLast().map { part in
        var trimmed = Substring(part)
        while trimmed.last == "." { trimmed = trimmed.dropLast() }
        return String(trimmed)
    }
    return (joined + parts.suffix(1)).joined(separator: ". ")
}
