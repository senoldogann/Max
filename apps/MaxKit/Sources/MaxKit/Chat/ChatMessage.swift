import Foundation

/// One line of chat, as the previews and the components need it.
///
/// This is a plain value type on purpose. The networked model arrives later from the
/// OpenAPI schema, and it maps onto this one at the edge.
public struct ChatMessage: Identifiable, Hashable, Sendable {

    /// Who wrote the message.
    public enum Role: String, CaseIterable, Sendable {
        /// Max.
        case assistant
        /// The owner.
        case owner

        /// True for the owner's messages, which are right-aligned and inverted.
        public var isOwner: Bool {
            self == .owner
        }
    }

    public let id: UUID
    public let role: Role
    public let text: String
    public let date: Date

    public init(id: UUID = UUID(), role: Role, text: String, date: Date = .now) {
        self.id = id
        self.role = role
        self.text = text
        self.date = date
    }
}
