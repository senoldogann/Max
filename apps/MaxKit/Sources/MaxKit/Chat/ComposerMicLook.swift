import SwiftUI

/// What the microphone control shows for a dictation state. Pure, so the tests cover it
/// on state and identifiers.
///
/// Only the idle mic and the recording mic take a tap. While dictation starts, downloads its
/// model or finishes, the control waits: it draws progress or one still ring in `textTertiary`
/// and names the phase to VoiceOver, so a second tap that does nothing has a reason the owner
/// can see and hear (task 499).
public enum ComposerMicLook: Equatable, Sendable {
    /// The idle mic: a tap starts dictation.
    case record
    /// The recording mic in `destructive`: a tap stops dictation and finalizes the words.
    case stop
    /// A phase that takes no tap.
    case waiting(Wait)

    /// The three phases that take no tap.
    public enum Wait: String, CaseIterable, Equatable, Sendable {
        /// Asking for the microphone, checking the model and starting the capture.
        case starting
        /// Downloading the on-device model this locale needs.
        case downloading
        /// The microphone stopped; the recognizer is finalizing the last words.
        case finishing

        /// The accessibility identifier the waiting control carries: one per phase, so a UI
        /// test tells them apart without reading words.
        public var identifier: String { "chat-composer-\(rawValue)" }

        /// What VoiceOver says while the phase runs.
        public var label: LocalizedStringResource {
            switch self {
            case .starting: localized("Starting dictation…", table: "Chat")
            case .downloading: localized("Downloading the dictation model…", table: "Chat")
            case .finishing: localized("Finishing dictation…", table: "Chat")
            }
        }
    }

    /// The look for a dictation state. Only a recording offers stop; a start, a download and
    /// a finish wait.
    public static func of(_ state: DictationState) -> ComposerMicLook {
        switch state {
        case .idle: .record
        case .recording: .stop
        case .starting: .waiting(.starting)
        case .downloading: .waiting(.downloading)
        case .finishing: .waiting(.finishing)
        }
    }

    /// True only for the two looks that take a tap now.
    public var acceptsTap: Bool {
        switch self {
        case .record, .stop: true
        case .waiting: false
        }
    }
}

/// What the send circle shows (task 803): the arrow while idle, the
/// queue glyph while Max replies, because sending then queues behind
/// the reply ("Waiting in line") exactly as before.
public enum ComposerSendLook: Equatable, Sendable {
    case idle
    case queue

    public static func of(replying: Bool) -> ComposerSendLook {
        replying ? .queue : .idle
    }

    public var icon: MaxIcon { self == .queue ? .queue : .send }

    /// The accessibility value a UI test reads: "idle" or "queue".
    public var value: String { self == .queue ? "queue" : "idle" }

    public var label: LocalizedStringResource {
        self == .queue
            ? localized("Add to queue", table: "Chat")
            : localized("Send", table: "Shared")
    }
}

/// One control on the composer's right. The composer draws exactly the list
/// `controls(dictation:canSend:canStopReply:)` returns, so the tests cover which controls show.
public enum ComposerTrailing: Hashable, Sendable {
    /// The recording mic in `destructive`: a tap stops dictation.
    case stopDictation
    /// The mic's place while a phase takes no tap.
    case waiting(ComposerMicLook.Wait)
    /// The send circle: the draft has content.
    case send
    /// The idle mic: a tap starts dictation.
    case record
    /// The filled stop circle: a tap stops the running reply.
    case stopReply

    /// The controls for one composer state, left to right. A recording offers only stop, a
    /// finish only its ring, and a draft with content offers send. Otherwise the mic, or the
    /// spinner in its place while dictation starts or downloads, is followed by stop while a
    /// reply runs, so a long model download never hides the reply's stop or the draft's send
    /// (PR #537 review).
    public static func controls(
        dictation: DictationState, canSend: Bool, canStopReply: Bool
    ) -> [ComposerTrailing] {
        let look = ComposerMicLook.of(dictation)
        if look == .stop { return [.stopDictation] }
        if look == .waiting(.finishing) { return [.waiting(.finishing)] }
        if canSend { return [.send] }
        let mic: ComposerTrailing
        switch look {
        case let .waiting(wait): mic = .waiting(wait)
        case .record, .stop: mic = .record
        }
        return canStopReply ? [mic, .stopReply] : [mic]
    }
}

/// The mic's place while a phase takes no tap (`ComposerTrailing.waiting`):
/// progress while dictation starts or downloads its model, and one full still
/// ring while the last words finalize, so the two looks differ without words.
/// Reduce Motion holds the spinner still as the system draws it.
struct ComposerWaitingGlyph: View {
    let wait: ComposerMicLook.Wait

    var body: some View {
        switch wait {
        case .starting, .downloading:
            ProgressView()
                .progressViewStyle(.circular)
                .controlSize(.small)
                .tint(MaxTheme.ColorToken.textTertiary.color)
                .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                .accessibilityHidden(true)
        case .finishing:
            MaxIcon.microphone.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                .overlay {
                    Circle().strokeBorder(
                        MaxTheme.ColorToken.textTertiary.color, lineWidth: 1.5
                    )
                }
                .accessibilityHidden(true)
        }
    }
}
