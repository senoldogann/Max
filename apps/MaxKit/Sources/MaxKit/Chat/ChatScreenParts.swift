import Foundation
import SwiftUI

/// A short failure or notice in the chat: a 16 pt glyph and one caption
/// sentence in `textSecondary`. Red is only on the glyph of a failure, so
/// the sentence keeps 4.5:1 and the screen keeps its one accent.
struct ChatNotice: View {
    let icon: MaxIcon
    let iconColor: MaxTheme.ColorToken
    let text: String
    /// Leading under an assistant reply or the transcript, trailing under
    /// the owner's message the notice belongs to.
    let alignment: HorizontalAlignment

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(iconColor.color)
                .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .multilineTextAlignment(alignment == .trailing ? .trailing : .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: alignment == .trailing ? .trailing : .leading)
    }
}

/// The line under the composer while the chat shows saved history: that Max
/// on the Mac cannot be reached, why it probably is when the phone can name
/// a cause, and when the history it shows was saved.
///
/// The headline is the same whatever the cause, so the line always says the
/// same first thing; the cause, when there is one, follows it. A language
/// may put the saved time first in its sentence: the Turkish saved-chat line
/// reads "%@ kaydedilen sohbet gösteriliyor.", so a time such as "şimdi"
/// opens that sentence with a lower-case letter. Every sentence starts with
/// a capital here, in the locale's own case rules, before the line reaches
/// the screen. A sentence that starts with a number ("5 dk önce…") is left
/// alone, so the word after the number keeps its case.
public func chatOfflineNotice(
    cause: OfflineCause?,
    savedAt: Date,
    now: Date,
    calendar: Calendar,
    locale: Locale
) -> String {
    var sentences = [
        String(
            localized: LocalizedStringResource(
                "Can’t reach Max on your Mac.", table: "Chat", locale: locale, bundle: .module
            )
        )
    ]
    if let cause {
        sentences.append(offlineCauseSentence(cause: cause, now: now, locale: locale))
    }
    let savedText = relativeTimeText(savedAt, now: now, calendar: calendar, locale: locale)
    sentences.append(
        String(
            localized: LocalizedStringResource(
                "Showing the chat saved \(savedText).", table: "Chat", locale: locale, bundle: .module
            )
        )
    )
    return startingEverySentenceUpper(sentences.joined(separator: " "), locale: locale)
}

/// The text with the first letter of every sentence uppercased in `locale`:
/// Turkish keeps its dotted İ and its Ş this way. Only a letter is
/// uppercased; a sentence that starts with a number or a quote is left as
/// it is.
func startingEverySentenceUpper(_ text: String, locale: Locale) -> String {
    var result = ""
    var isAtSentenceStart = true
    for character in text {
        if isAtSentenceStart {
            if character == " " {
                result.append(character)
                continue
            }
            isAtSentenceStart = false
            if character.isLetter {
                result += String(character).uppercased(with: locale)
                continue
            }
        }
        result.append(character)
        if character == "." || character == "!" || character == "?" {
            isAtSentenceStart = true
        }
    }
    return result
}

/// The line under the composer while the chat shows saved history because
/// Max on the Mac cannot be reached, with the way back.
///
/// The sentence and the button stay separate elements, so VoiceOver and
/// the UI tests reach the sentence as text and "Try again" as a button.
struct ChatOfflineRow: View {
    let notice: String
    let isRetrying: Bool
    let onRetry: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            MaxIcon.plug.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(notice, style: .caption)
                // Two lines is what the sentence takes at the column's width;
                // the cap keeps a zero-width minimum-size measurement from
                // wrapping it a word per line and pushing the composer below
                // the window (task 570, PR #432).
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("chat-offline-notice")
            MaxStateButton(
                action: MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: isRetrying, perform: onRetry)
            )
        }
        .padding(.leading, 14)
        .padding(.trailing, 4)
        .padding(.vertical, 4)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
    }
}

/// What an empty transcript shows: a spinner while the chat loads, and
/// in a new chat the mascot centred above a quiet prompt, in the space
/// above the composer. The Mac passes no session while its inspector
/// header shows the large mascot, so the two never show together; the
/// first message removes this whole state, mascot and all.
struct ChatEmptyState: View {
    let isLoading: Bool
    /// The session whose mascot centres above the prompt, or nil while
    /// another place shows it.
    let mascotSession: ChatSession?

    var body: some View {
        Group {
            if isLoading {
                ProgressView()
                    .accessibilityLabel(Text(localized("Loading the chat", table: "Chat")))
            } else {
                VStack(spacing: MaxTheme.Spacing.screenMargin) {
                    if let mascotSession {
                        ChatEmptyMascot(session: mascotSession)
                    }
                    MaxTheme.text(localized("What shall we do today?", table: "Chat"), style: .rowSubtitle)
                        .multilineTextAlignment(.center)
                }
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// The empty chat's centre mascot on both platforms: the same
/// `AvatarView` and chat avatar state as the header, at the Appearance
/// size and disc, bobbing gently while the chat waits. The session is
/// read here, so a run moving on redraws only the mascot. Reduce
/// Motion holds it still — no bob, and `AvatarView` shows its still
/// instead of the clip.
private struct ChatEmptyMascot: View {
    let session: ChatSession
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Turns on once the mascot appears; the repeating animation
    /// carries the rest, and leaving the empty chat ends both.
    @State private var bobbing = false

    var body: some View {
        AvatarView(
            state: session.avatarState,
            size: appearance.tokens.avatarDiameter,
            background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
            onReactionFinished: { session.reactionFinished($0) }
        )
        .offset(y: bobbing ? -4 : 4)
        .accessibilityIdentifier(ChatMascotPlacement.emptyChat.accessibilityIdentifier)
        .onAppear {
            guard emptyChatMascotBobs(reduceMotion: reduceMotion) else { return }
            withAnimation(.easeInOut(duration: 1.6).repeatForever(autoreverses: true)) {
                bobbing = true
            }
        }
    }
}

/// The row above the composer while the owner edits a sent message: what the
/// composer will do with the next send, and the way out of it.
///
/// The sentence and the button stay separate elements, so VoiceOver and the UI
/// tests reach the sentence as text and "Cancel" as a button.
struct ChatEditingRow: View {
    let onCancel: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            MaxIcon.pencil.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.text(localized("Editing your message", table: "Chat"), style: .caption)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("chat-editing-message")
            MaxStateButton(
                action: MaxStateAction(title: localized("Cancel", table: "Shared"), isRunning: false, perform: onCancel)
            )
        }
        .padding(.leading, 14)
        .padding(.trailing, 4)
        .padding(.vertical, 4)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
    }
}

/// Three dots pulsing big to small in turn while Max works or a reply is
/// being collected, in a bubble as tall as a one-line reply. Reduce Motion
/// keeps the static dots.
///
/// The pulse is one repeating animation started when the dots appear: the
/// render loop interpolates it, so no body runs per frame while Max works.
struct TypingDots: View {
    /// False when the dots already sit inside a bubble lane, standing in
    /// for the next part of a reply arriving part by part.
    var showsLane = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// One body line, so the dots' bubble matches a one-line reply.
    @ScaledMetric(relativeTo: .body) private var lineHeight: CGFloat = 22
    /// Turns on once the dots appear; the repeating animation carries the rest.
    @State private var pulsing = false

    var body: some View {
        Group {
            if showsLane {
                ChatBubbleLane(trailing: false) { dotsBubble }
            } else {
                dotsBubble
            }
        }
        .onAppear { pulsing = true }
    }

    private var dotsBubble: some View {
        HStack(spacing: 6) {
            ForEach(0..<3, id: \.self) { index in
                dot(index)
            }
        }
        .frame(height: lineHeight)
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
        .background(
            MaxTheme.ColorToken.assistantBubble.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
        )
    }

    /// Small and faint to full and back on a 0.9 s cycle, each dot 0.15 s
    /// after the one before it. The animation is scoped to the dot's scale
    /// and opacity, so it never moves the bubble.
    @ViewBuilder
    private func dot(_ index: Int) -> some View {
        let circle = Circle()
            .fill(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: 7, height: 7)
        if reduceMotion {
            circle
        } else {
            circle.animation(Self.pulse(index)) { content in
                content
                    .scaleEffect(pulsing ? 1 : 0.55)
                    .opacity(pulsing ? 1 : 0.4)
            }
        }
    }

    private static func pulse(_ index: Int) -> Animation {
        .easeInOut(duration: 0.45).repeatForever(autoreverses: true).delay(Double(index) * 0.15)
    }
}
