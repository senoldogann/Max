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

/// The line under the composer while the chat shows saved history because
/// Max on the Mac cannot be reached, with the way back.
///
/// The sentence and the button stay separate elements, so VoiceOver and
/// the UI tests reach the sentence as text and "Try again" as a button.
struct ChatOfflineRow: View {
    let savedText: String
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
            MaxTheme.text(
                localized("Can’t reach Max on your Mac. Showing the chat saved \(savedText)."),
                style: .caption
            )
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            MaxStateButton(
                action: MaxStateAction(title: localized("Try again"), isRunning: isRetrying, perform: onRetry)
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

/// What an empty transcript shows: a spinner while the chat loads, and a
/// quiet prompt in a new chat, centered in the space above the composer.
struct ChatEmptyState: View {
    let isLoading: Bool

    var body: some View {
        Group {
            if isLoading {
                ProgressView()
                    .accessibilityLabel(Text(localized("Loading the chat")))
            } else {
                MaxTheme.text(localized("What shall we do today?"), style: .rowSubtitle)
                    .multilineTextAlignment(.center)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// Three dots pulsing big to small in turn while Max works or a reply is
/// being collected, in a bubble as tall as a one-line reply. Reduce Motion
/// keeps the static dots.
struct TypingDots: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// One body line, so the dots' bubble matches a one-line reply.
    @ScaledMetric(relativeTo: .body) private var lineHeight: CGFloat = 22

    var body: some View {
        ChatBubbleLane(trailing: false) {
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
    }

    @ViewBuilder
    private func dot(_ index: Int) -> some View {
        if reduceMotion {
            circle(scale: 1, opacity: 1)
        } else {
            TimelineView(.animation) { context in
                let pulse = Self.pulse(at: context.date, index: index)
                circle(scale: 0.55 + 0.45 * pulse, opacity: 0.4 + 0.6 * pulse)
            }
        }
    }

    private func circle(scale: CGFloat, opacity: Double) -> some View {
        Circle()
            .fill(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: 7, height: 7)
            .scaleEffect(scale)
            .opacity(opacity)
    }

    /// 1 at the dot's turn, 0 half a cycle later; each dot starts 0.15 s
    /// after the one before it, on a 0.9 s cycle.
    private static func pulse(at date: Date, index: Int) -> Double {
        let cycle = 0.9
        let local = (date.timeIntervalSinceReferenceDate - Double(index) * 0.15)
            .truncatingRemainder(dividingBy: cycle)
        return 0.5 + 0.5 * cos(2 * Double.pi * local / cycle)
    }
}
