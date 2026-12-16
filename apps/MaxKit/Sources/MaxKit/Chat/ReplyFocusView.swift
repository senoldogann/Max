import SwiftUI

/// Replying opens a focused view (task 926): the chat column blurs
/// and dims, only the chosen message shows above the composer with
/// its time, mascot and name top centre, glass close top right, and
/// the one real composer keeps draft, focus and reply target — no
/// new reply model. Closing (X, backdrop, drag down, Escape) sends
/// nothing: draft and target stay armed as the chip. The overlay is
/// the chat column alone on the Mac. Reduce Transparency: solid
/// dim. Reduce Motion: no zoom, a crossfade instead.

/// The quoted message's height cap: 216 pt, never more than 40% of
/// the height visible above the keyboard (the window on the Mac); a
/// longer quote scrolls inside.
func replyFocusQuoteCap(visibleHeight: CGFloat) -> CGFloat { min(216, max(0, visibleHeight) * 0.4) }

/// A drag down past this many points closes the layer (the mockup's
/// threshold); a shorter one settles back.
func replyFocusDragCloses(translationHeight: CGFloat) -> Bool { translationHeight > 90 }

struct ReplyFocusLayer: View {
    let session: ChatSession
    let target: ChatReplyTarget
    /// The composer area's top edge (global), keyboard and all.
    let composerTopY: CGFloat

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @State private var dragOffset: CGFloat = 0
    @State private var quotedHeight: CGFloat = 0  // so the scroll area hugs the quote

    /// The answered message, while the transcript still holds it.
    private var message: ChatMessage? {
        guard let id = target.quote.targetID else { return nil }
        return session.transcript.messages.first { $0.id == id }
    }

    private var isOwner: Bool { message?.role.isOwner ?? target.quote.isOwnerAuthor }

    var body: some View {
        GeometryReader { geo in
            let bottomInset = composerTopY.isFinite ? max(0, geo.frame(in: .global).maxY - composerTopY) : 0
            ZStack {
                backdrop
                VStack(spacing: 0) {
                    header
                    Spacer(minLength: 12)
                    quoted(visibleHeight: max(0, geo.size.height - bottomInset))
                }
                .padding(.bottom, bottomInset + 10)
            }
            .offset(y: dragOffset)
            .opacity(dragOffset > 0 ? max(0.4, 1 - dragOffset / 420) : 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reply-focus-layer")
    }

    /// The dim over the chat; a tap or drag down closes it.
    @ViewBuilder
    private var backdrop: some View {
        let dim = Rectangle().fill(Color.black.opacity(reduceTransparency ? 0.72 : 0.28))
        Group { if reduceTransparency { dim } else { dim.background(.ultraThinMaterial) } }
        .contentShape(Rectangle())
        .onTapGesture { session.closeReplyFocus() }
        .simultaneousGesture(
            DragGesture(minimumDistance: 24)
                .onChanged { dragOffset = max(0, $0.translation.height) }
                .onEnded { value in
                    if replyFocusDragCloses(translationHeight: value.translation.height) {
                        session.closeReplyFocus()
                    } else if reduceMotion {
                        dragOffset = 0
                    } else {
                        withAnimation(.spring(duration: 0.3)) { dragOffset = 0 }
                    }
                }
        )
        .accessibilityHidden(true)
    }

    private var header: some View {
        ZStack(alignment: .top) {
            VStack(spacing: 3) {
                AvatarView(state: session.avatarState, size: 56,
                           background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                           onReactionFinished: { session.reactionFinished($0) })
                    .allowsHitTesting(false)
                Text(localized("Max", table: "Shared")).font(MaxTheme.TextStyle.rowTitle.font)
                Text(
                    target.quote.isOwnerAuthor
                        ? localized("Replying to yourself", table: "Chat")
                        : localized("Replying to Max", table: "Chat")
                )
                .font(MaxTheme.TextStyle.caption.font)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            .accessibilityElement(children: .combine)
            HStack { Spacer(); closeButton }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 18)
    }

    private var closeButton: some View {
        Button { session.closeReplyFocus() } label: {
            MaxIcon.close.view(size: 18)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .maxGlassCircle()
        // Escape closes (Mac, iPhone hardware keyboard alike).
        .keyboardShortcut(.escape, modifiers: [])
        .accessibilityLabel(Text(localized("Close", table: "Shared")))
        .accessibilityIdentifier("reply-focus-close")
    }

    private func quoted(visibleHeight: CGFloat) -> some View {
        VStack(alignment: isOwner ? .trailing : .leading, spacing: 6) {
            if let message {
                Text(verbatim: ChatTimeSeparator(date: message.date, includesDay: true)
                    .label(calendar: calendar, locale: locale, now: .now))
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            ScrollView {
                quotedContent
                    .frame(maxWidth: .infinity, alignment: isOwner ? .trailing : .leading)
                    .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height in
                        if quotedHeight != height { quotedHeight = height }
                    }
            }
            .frame(height: min(max(quotedHeight, 1), replyFocusQuoteCap(visibleHeight: visibleHeight)))
            .scrollBounceBehavior(.basedOnSize)
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .readableColumn()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reply-focus-message")
    }

    /// Card thumbnail, owner's bubble, or Max's plain text.
    @ViewBuilder
    private var quotedContent: some View {
        if target.quote.itemTitle != nil {
            HStack(spacing: 10) {
                ReplyThumbnail(quote: target.quote, images: session.cardImages, size: 56)
                Text(verbatim: replyChipTitle(target.quote))
                    .font(MaxTheme.TextStyle.rowSubtitle.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                Spacer(minLength: 0)
            }
            .padding(10)
            .background(MaxTheme.ColorToken.surface.color,
                        in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
        } else if let message {
            ChatBubbleLane(trailing: isOwner, fullWidth: !isOwner) {
                VStack(alignment: .leading, spacing: 10) {
                    if message.text.isEmpty, message.pictures.isEmpty,
                        attachmentsBesidePictures(message).isEmpty
                    {
                        snippetText
                    } else {
                        if !message.text.isEmpty {
                            MarkdownBlocksView(
                                content: message.text, headingScale: .bubble, lists: !isOwner,
                                textStyle: chatTextStyle, foreground: quoteForeground,
                                codeForeground: isOwner ? nil : MaxTheme.ColorToken.textSecondary.color,
                                linkColor: isOwner ? quoteForeground : Color(pair: appearance.tokens.accent),
                                blockSurface: MaxTheme.ColorToken.assistantBubble.color)
                        }
                        if !message.pictures.isEmpty {
                            HStack(spacing: 8) {
                                ForEach(Array(message.pictures.enumerated()), id: \.element.id) { position, picture in
                                    ChatPictureView(picture: picture, position: position,
                                                    count: message.pictures.count,
                                                    loader: session.pictureLoader, role: message.role)
                                        .frame(width: 72, height: 72).clipped()
                                }
                            }
                        }
                        if !attachmentsBesidePictures(message).isEmpty {
                            MessageAttachments(attachments: attachmentsBesidePictures(message),
                                               loader: session.attachmentLoader)
                        }
                    }
                }
                .padding(.horizontal, isOwner ? 16 : 0)
                .padding(.vertical, isOwner ? 11 : 0)
                .background(isOwner ? Color(pair: appearance.tokens.userBubble) : Color.clear,
                            in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            }
        } else {
            snippetText
        }
    }

    /// The owner's bubble ink, or plain text ink for Max's message.
    private var quoteForeground: Color {
        isOwner ? Color(pair: appearance.tokens.onUserBubble) : MaxTheme.ColorToken.textPrimary.color
    }

    private var snippetText: some View {
        Text(verbatim: replyChipTitle(target.quote))
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
    }

    /// `macChatBody` on the Mac, `body` on iOS, as the bubble draws it.
    private var chatTextStyle: MaxTheme.TextStyle {
        #if os(macOS)
            .macChatBody
        #else
            .body
        #endif
    }
}
