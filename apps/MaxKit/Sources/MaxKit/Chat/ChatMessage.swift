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
    /// Why the reply to this message never arrived, shown under it; nil when it did.
    public internal(set) var failure: String?
    /// Preserve the source in offline history so the current locale can render it on read.
    var failureSource: MessageFailureOut? = nil
    var needsSendReview = false
    /// Failed notification reply (task 930): Try again / Dismiss stay.
    var notificationReplyFailed = false
    /// The engine says this message's cut-off run may be resumed
    /// (task 346): its failure carries `can_resume` and the run it
    /// belongs to is named, so the Resume button has a route to call.
    var canResumeRun: Bool {
        failureSource?.canResume == true && runID != nil
    }
    var runID: String?
    var skillProposalID: String?
    var runState: ChatRunState?
    /// The wire role when the engine sent one this build does not know;
    /// nil for `user` and `assistant`. The message still shows on the
    /// assistant side, and a newer app can render the raw role properly.
    var rawRole: String? = nil
    /// Keep a newer engine's unknown kind when rewriting offline history.
    var messageKind: MessageKind?
    /// The user turn a scheduled run appended to its home chat (task
    /// 567): the chat draws it as a quiet event line, never the owner's
    /// bubble, and it cannot be edited or asked again.
    public var isScheduledEvent: Bool { messageKind == .scheduledEvent }
    var engineCopy: EngineMessageCopy? = nil
    /// The card lists this reply carries, in display order. Empty for a plain
    /// text message and for an unknown items envelope.
    public internal(set) var cardLists: [CardList] = []
    /// The questions this reply asks, with the owner's answer once the
    /// transcript holds one. Empty for a plain text message and for an
    /// unknown items envelope.
    public internal(set) var questions: [AskQuestion] = []
    /// The files this message carries, in the order they were sent
    /// (task 574). Empty for a message without attachments.
    public internal(set) var attachments: [ChatAttachment] = []
    /// The mail drafts and replies this message carries (task 612). Empty for
    /// a plain text message and for an unknown items envelope.
    public internal(set) var mailCards: [MailCard] = []
    /// The office files this message carries (task 865). Empty for a
    /// plain text message and for an unknown items envelope.
    public internal(set) var officeFileCards: [OfficeFileCard] = []
    /// The message draft cards this reply carries (task 866). Empty for a
    /// plain text message and for an unknown items envelope.
    public internal(set) var messageDraftCards: [MessageDraftCard] = []
    /// The quote an owner reply draws above its text; nil when it replies
    /// to nothing.
    public internal(set) var replyQuote: ChatReplyQuote?
    /// The pictures this message carries, in display order: a reply's
    /// drawn pictures, or images the owner sent. Empty for a plain
    /// text message and for files that are not images (task 623).
    public internal(set) var pictures: [ChatPicture] = []
    /// The approximate location this owner turn carried (task 460);
    /// the bubble draws it as a chip. Nil on every other message.
    public var location: TurnLocation? = nil

    public init(id: UUID, role: Role, text: String, date: Date, failure: String?) {
        self.id = id
        self.role = role
        self.text = text
        self.date = date
        self.failure = failure
    }
}
