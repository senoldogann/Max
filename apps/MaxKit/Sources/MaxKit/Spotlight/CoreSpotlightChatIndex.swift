import CoreSpotlight
import Foundation
import UniformTypeIdentifiers

/// The one place CoreSpotlight is called: the plain values from
/// `SpotlightChat.swift` become searchable items here, and the framework's
/// failures are swallowed.
///
/// Spotlight is a convenience: a chat that failed to index still shows in
/// the drawer and the app, so a failure is not worth a banner. The next
/// load replaces the same identifiers and repairs it.
public struct CoreSpotlightChatIndex: SpotlightChatIndexing {
    public init() {}

    public func index(_ chats: [SpotlightChat]) async {
        guard !chats.isEmpty else { return }
        let items = chats.map(spotlightItem(for:))
        await withCheckedContinuation { continuation in
            CSSearchableIndex.default().indexSearchableItems(items) { _ in
                continuation.resume()
            }
        }
    }

    public func remove(conversationIDs: [String]) async {
        guard !conversationIDs.isEmpty else { return }
        let identifiers = conversationIDs.map(spotlightChatIdentifier(for:))
        await withCheckedContinuation { continuation in
            CSSearchableIndex.default().deleteSearchableItems(withIdentifiers: identifiers) { _ in
                continuation.resume()
            }
        }
    }
}

/// The searchable item for one chat: its identifier, its domain and its
/// values.
public func spotlightItem(for chat: SpotlightChat) -> CSSearchableItem {
    CSSearchableItem(
        uniqueIdentifier: chat.identifier,
        domainIdentifier: spotlightChatDomainIdentifier,
        attributeSet: spotlightAttributeSet(for: spotlightAttributes(for: chat))
    )
}

/// The attribute set for one chat's values.
public func spotlightAttributeSet(for attributes: SpotlightChatAttributes) -> CSSearchableItemAttributeSet {
    let set = CSSearchableItemAttributeSet(contentType: .text)
    set.title = attributes.title
    set.contentDescription = attributes.contentDescription
    set.keywords = attributes.keywords
    set.contentModificationDate = attributes.contentModificationDate
    return set
}
