import SwiftUI

/// The composer and the status lines under it, split out of
/// `ChatScreen.swift` for the 400-line rule. The members are
/// internal, not private, because the screen's body and
/// transcript read them from that file.
extension ChatScreen {
    /// The composer and the status lines under it, in the bottom safe-area bar so the
    /// transcript scrolls under them. The bar has no background of its own; only the
    /// composer's surface and the offline row keep their opaque `surface` fills.
    var composerArea: some View {
        VStack(spacing: 8) {
            if session.editingMessageID != nil {
                ChatEditingRow(onCancel: { session.cancelEditingMessage() })
            } else if SkillSlashDraft(session.draft).isSlashLeading {
                SkillComposerLane(session: session)
            }
            // The picker host owns the photo, video, camera and file
            // presentation (and the Mac's drop and paste on the
            // composer); picked files go to the session, which
            // prepares and uploads them as chips.
            AttachmentPickerHost(
                isEnabled: session.canAttach,
                // The session's limit in force (the engine's, or the
                // fallback before a version answer), not a copy of
                // the number here.
                remainingCount: max(
                    0,
                    session.currentAttachmentLimits.maxPerMessage
                        - session.pendingAttachments.count
                ),
                selectionGeneration: session.selectionGeneration,
                onPicked: { session.addAttachments($0, selectionGeneration: $1) }
            ) { onAttach in
                Composer(
                    text: draftBinding,
                    placeholder: composerPlaceholder,
                    placeholderColor: session.isReadOnly ? .textSecondary : .textTertiary,
                    onSend: {
                        let text = session.draft
                        let scope = session.skillScope
                        let pin = session.skillPin
                        let dictated = session.draftIsDictated
                        let edit = session.editingMessageID
                        let isNewSlash = edit == nil && SkillSlashDraft(text).isSlashLeading
                        Task {
                            guard session.draft == text, session.draftIsDictated == dictated,
                                  session.editingMessageID == edit,
                                  !isNewSlash || (session.skillScope == scope && session.skillPin == pin)
                            else { return }
                            await session.sendFromComposer(
                                language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
                            )
                        }
                    },
                    onMic: { Task { await session.toggleDictation() } },
                    // A second tap while the stop is in flight is ignored by the session.
                    onStop: session.canStopRun ? { Task { await session.stopCurrentRun() } } : nil,
                    dictation: session.dictation.state,
                    coveredByDrawer: isBehindDrawer,
                    focusRequested: session.isComposerFocusRequested,
                    onFocused: { session.composerFocusHandled() },
                    isFocused: $composerFocused,
                    attachments: session.pendingAttachments,
                    canAttach: session.canAttach,
                    onAttach: onAttach,
                    onRemoveAttachment: { session.removePendingAttachment(id: $0) },
                    onRetryAttachment: { session.retryPendingAttachment(id: $0) },
                    canSend: session.canSendDraft,
                    neverAsk: session.neverAskIndicator,
                    // The reply row sits inside the composer, hidden while
                    // an edit or a skill lane owns the space above it.
                    replyTarget: session.editingMessageID == nil
                        && !SkillSlashDraft(session.draft).isSlashLeading
                        ? session.visibleReplyTarget : nil,
                    replyImages: session.cardImages,
                    onClearReply: { session.clearReplyTarget() }
                )
                .disabled(!session.canCompose)
                .background(alignment: .top) {
                    ComposerMascotCompanion(
                        mode: resolveComposerMascotMode(
                            draftText: session.draft,
                            isBehindDrawer: isBehindDrawer,
                            isReadOnly: session.isReadOnly
                        ),
                        draftLength: session.draft.count
                    )
                    // Only the bottom few points sit behind the rim;
                    // the whole face stays above the composer.
                    .offset(y: -(ComposerMascotCompanion.height - 6))
                }
            }
            // Failed replies whose chat is not open (task 936), e.g.
            // deleted (terminal 404): copy or dismiss here, never sent
            // into this or another chat.
            ForEach(session.orphanedFailedReplies, id: \.messageID) { reply in
                HStack(spacing: 8) {
                    Text(localized("Not sent", table: "Chat")).lineLimit(1)
                    Text(reply.text).lineLimit(1).truncationMode(.tail)
                    Spacer()
                    MaxStateButton(action: MaxStateAction(
                        title: localized("Copy text", table: "Chat"), isRunning: false,
                        perform: { copyToClipboard(reply.text) }))
                    MaxStateButton(action: MaxStateAction(
                        title: localized("Dismiss", table: "ShareMessages"), isRunning: false,
                        perform: { session.dismissNotificationReply(reply.messageID) }))
                }
            }
            dictationStatus
            readOnlyStatus
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 8)
        .padding(.bottom, 10)
        // The chat appearing refetches the policy behind the Never
        // ask pill, so a relaunch or a return from Settings never
        // shows yesterday's mode (task 830). Foreground returns and
        // the watch poll keep it fresh after that.
        .task { await session.refreshNeverAsk(force: true) }
        // On the Mac, the composer's edges line up with the transcript column.
        .readableColumn()
        #if os(macOS)
            // The open chat owns its browsing run's stream on the Mac,
            // whether the card or the inspector draws the frame.
            .background {
                if showsLiveBrowserCard(session.transcript), let model = session.liveBrowserModel {
                    ChatLiveBrowserOwner(model: model)
                        .id(model.id)
                }
            }
        #endif
        // The card, the mini player and the viewer need their shared
        // models before they can render a frame: create both when a live
        // picture first shows, and keep them with the session after.
        // Creating a model starts no stream; a view appearing does.
        .task(id: liveWatchKind(for: session.transcript)) {
            if liveWatchKind(for: session.transcript) != nil {
                _ = await session.makeLiveBrowserModel()
                _ = await session.makeLiveDesktopModel()
            }
        }
        // The mini player floats above the composer: report where the
        // composer area starts, keyboard and all.
        .onGeometryChange(for: CGFloat.self, of: { $0.frame(in: .global).minY }) { top in
            if composerTopY != top { composerTopY = top }
        }
        // The live view's controls act on the run this chat follows;
        // keep the shared model naming it as runs start and end.
        .task(id: session.runningRunID) {
            if let model = session.liveBrowserModel {
                session.syncLiveControl(to: model)
            }
        }
        .task(id: session.transcript.hasPendingHelp) {
            if let model = session.liveBrowserModel {
                session.syncLiveControl(to: model)
            }
        }
        .sheet(isPresented: $showingLiveViewer) {
            if let browser = session.liveBrowserModel,
                let desktop = session.liveDesktopModel
            {
                // A secret card waiting on the owner banners over the
                // full-screen viewer too, so opening the live view never
                // hides the question the run is waiting on.
                LiveViewerSheet(
                    browser: browser,
                    desktop: desktop,
                    choice: liveViewerChoice,
                    pendingSecret: session.transcript.pendingSecretRequest,
                    onSaveSecret: { id, value in
                        Task { await session.saveSecret(id: id, value: value) }
                    },
                    onCancelSecret: { id in
                        Task { await session.cancelSecret(id: id) }
                    }
                )
            } else if let model = session.liveBrowserModel {
                // One model could not be made (no live URL for it): the
                // browser sheet still opens on the one that exists.
                ChatBrowserSheet(
                    model: model,
                    pendingSecret: session.transcript.pendingSecretRequest,
                    onSaveSecret: { id, value in
                        Task { await session.saveSecret(id: id, value: value) }
                    },
                    onCancelSecret: { id in
                        Task { await session.cancelSecret(id: id) }
                    }
                )
            }
        }
    }

    /// What the empty composer says: it writes as usual while Max answers,
    /// says the message will wait while the chat is offline but can still
    /// take one, and says Max is offline where it cannot.
    var composerPlaceholder: LocalizedStringResource {
        // With a reply armed the composer answers the quote.
        if session.visibleReplyTarget != nil, !session.isReadOnly {
            return localized("Reply", table: "Push")
        }
        if !session.isReadOnly { return localized("Message", table: "Shared") }
        return session.canCompose ? localized("Offline. Sends when Max is back.", table: "Chat") : localized("Max is offline", table: "Chat")
    }

    /// The text field's binding: writes go through the session so an edit clears the
    /// dictated flag.
    var draftBinding: Binding<String> {
        Binding(
            get: { session.draft },
            set: { session.setDraft($0) }
        )
    }

    /// The saved-history line under the composer, with a way back to the live chat.
    @ViewBuilder
    var readOnlyStatus: some View {
        if session.isReadOnly, let savedAt = session.cacheSavedAt {
            // One instant for the cause and for the times the line shows.
            let now = Date.now
            ChatOfflineRow(
                notice: chatOfflineNotice(
                    cause: session.lostCause(now: now),
                    savedAt: savedAt,
                    now: now,
                    calendar: calendar,
                    locale: locale
                ),
                isRetrying: session.isLoading,
                onRetry: { Task { _ = await session.start() } }
            )
        }
    }

    /// The session's one-time notice, as an alert the owner dismisses.
    var noticeBinding: Binding<Bool> {
        Binding(
            get: { session.notice != nil },
            set: { isPresented in if !isPresented { session.dismissNotice() } }
        )
    }

    /// The dictation download or failure, if any, under the composer.
    @ViewBuilder
    var dictationStatus: some View {
        if session.dictation.state == .downloading {
            MaxTheme.text(localized("Downloading the dictation model…", table: "Chat"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        } else if let error = session.dictationError {
            // A refused microphone is fixed in Settings, so its notice
            // is the way there: the Microphone pane on the Mac, Max's
            // own page on iOS (task 870). Other failures only report.
            if error == .microphoneDenied, let url = microphoneSettingsURL {
                Button {
                    openURL(url)
                } label: {
                    ChatNotice(
                        icon: .alert, text: ownerFacingErrorText(for: error),
                        alignment: .leading
                    )
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("dictation-microphone-settings")
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            } else {
                ChatNotice(
                    icon: .alert, text: ownerFacingErrorText(for: error),
                    alignment: .leading
                )
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            }
        }
    }
}
