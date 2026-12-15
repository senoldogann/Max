import Foundation

extension ConversationTitleError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .missingKind:
            String(localized: "The conversation has no title kind.", table: "API", bundle: .module)
        }
    }
}

func engineConversationTitle(kind: ConversationTitleKind, locale: Locale) -> String? {
    switch kind {
    case .literal:
        return nil
    case .ideas:
        return EngineMessageKind.ideasPrompt.text(locale: locale)
    case .memoryTidy:
        return EngineMessageKind.memoryTidyPrompt.text(locale: locale)
    case .unknown:
        return nil
    }
}
