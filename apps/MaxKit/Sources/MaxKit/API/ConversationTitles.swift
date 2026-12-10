import Foundation

/// Who supplied the displayed title. The engine's legacy English is not display copy.
public enum ConversationTitleKind: String, Codable, CaseIterable, Sendable {
    case literal
    case ideas
    case memoryTidy = "memory_tidy"
}

public enum ConversationTitleError: Error, Equatable, LocalizedError {
    case missingKind
    case unknownKind(String)

    public var errorDescription: String? {
        switch self {
        case .missingKind:
            String(localized: "The conversation has no title kind.", bundle: .module)
        case .unknownKind(let kind):
            String(localized: "The conversation has an unknown title kind: \(kind).", bundle: .module)
        }
    }
}

func engineConversationTitle(kind: ConversationTitleKind, locale: Locale) -> String? {
    switch kind {
    case .literal:
        return nil
    case .ideas:
        return String(localized: LocalizedStringResource("Generate ideas", locale: locale, bundle: .module))
    case .memoryTidy:
        return String(localized: LocalizedStringResource("Tidy up memory", locale: locale, bundle: .module))
    }
}
