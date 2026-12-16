import SwiftUI

/// The composer's trailing controls (mic, waiting, send, stop) and the
/// round-control helpers they share with the attach menu, split out of
/// `Composer.swift` for the 400-line rule. The members are internal, not
/// private, because the composer's body reads them from that file.
extension Composer {
    /// The controls on the right, in the order the pure rule gives them.
    /// Internal, not private: the composer's body in `Composer.swift`
    /// places them.
    var trailingControls: some View {
        HStack(spacing: 0) {
            ForEach(
                ComposerTrailing.controls(
                    dictation: dictation,
                    canSend: showsSend,
                    canStopReply: onStop != nil
                ),
                id: \.self
            ) { control in
                // Hidden at the button's own leaf under the composer's
                // case, not only with the capsule (task 656).
                trailingControl(control)
                    .accessibilityHidden(isCovered)
            }
        }
    }

    @ViewBuilder
    private func trailingControl(_ control: ComposerTrailing) -> some View {
        switch control {
        case .stopDictation:
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.destructive.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Stop dictation", table: "Chat")))
            .accessibilityIdentifier("chat-composer-stop")
        case let .waiting(wait):
            waitingControl(wait)
        case .send:
            // While a reply runs the stop control would show beside an
            // empty draft, so its presence is the replying signal: the
            // circle queues instead of sending (task 803).
            let look = ComposerSendLook.of(replying: onStop != nil)
            Button { send() } label: {
                target(
                    icon(look.icon, color: Color(pair: appearance.tokens.onAccent))
                        .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                        .maxProminentGlassSurface(
                            Circle(), tint: Color(pair: appearance.tokens.accent)
                        )
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(look.label))
            .accessibilityValue(Text(verbatim: look.value))
            .accessibilityIdentifier("composer-send")
        case .record:
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Record a voice message", table: "Chat")))
            .accessibilityIdentifier("chat-composer-record")
        case .stopReply:
            if let onStop {
                stopButton(onStop)
            }
        }
    }

    /// The mic's place while a start, a download or a finish takes no tap. It keeps the 36 pt
    /// control and the 44 pt target in the same slot, so the row does not move between phases.
    private func waitingControl(_ wait: ComposerMicLook.Wait) -> some View {
        Button(action: {}) {
            target(ComposerWaitingGlyph(wait: wait))
        }
        .buttonStyle(.plain)
        .disabled(!micLook.acceptsTap)
        .accessibilityLabel(Text(wait.label))
        .accessibilityIdentifier(wait.identifier)
    }

    /// A filled circle in the chat accent with a small rounded square: stop.
    private func stopButton(_ onStop: @escaping () -> Void) -> some View {
        Button(action: onStop) {
            target(
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(Color(pair: appearance.tokens.onAccent))
                    .frame(width: 12, height: 12)
                    .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                    .maxProminentGlassSurface(
                            Circle(), tint: Color(pair: appearance.tokens.accent)
                        )
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(localized("Stop the reply", table: "Chat")))
        .accessibilityIdentifier("chat-stop-reply")
    }

    /// A control's 44 pt touch target around its smaller drawing.
    // Internal, not private: the attach menu in `Composer.swift` uses it.
    func target(_ content: some View) -> some View {
        content
            .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Circle()).maxPointerCursor()
    }

    // Internal, not private: the attach menu in `Composer.swift` uses it.
    func icon(_ icon: MaxIcon, color: Color) -> some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
            .foregroundStyle(color)
    }
}
