import Foundation
import Observation
import SwiftUI
#if canImport(Accessibility)
    import Accessibility
#endif
#if os(macOS)
    import AppKit
#endif

/// How one export preparation ended (task 893): staged and
/// ready; refused (gone/unpaired/offline — detail closes with
/// the inline error); or unavailable (busy, in use, cancelled,
/// local staging failure — detail stays open with a caption).
enum LibraryExportOutcome {
    case staged(URL)
    case refused
    case unavailable
}

/// One item's export file for Share, Save to Photos or Show
/// in Finder (task 893). Every `prepare()` rechecks with the
/// engine first — fresh fetch, never cache or earlier stage —
/// so a deleted/pre-unpair item or offline engine is refused
/// instead of exported from kept bytes.
@MainActor
@Observable
final class LibraryExportPreparer {
    /// True while a recheck and staging are in flight.
    private(set) var isPreparing = false
    /// The staged temp file, once a recheck passed.
    private(set) var stagedURL: URL?

    private let item: LibraryEntry
    private let loader: AttachmentLoader
    private var videoLease: VideoFileLease?

    init(item: LibraryEntry, loader: AttachmentLoader) {
        self.item = item
        self.loader = loader
    }

    /// The item as a temp file, rechecked on every call; the
    /// previous stage is discarded first, never reused.
    func prepare() async -> LibraryExportOutcome {
        guard !isPreparing else { return .unavailable }
        discard()
        if item.isVideo, loader.isVideoInUse(id: item.id) {
            return .unavailable
        }
        isPreparing = true
        defer { isPreparing = false }
        var lease: VideoFileLease?
        do {
            let url: URL
            if item.isVideo {
                guard let video = await loader.freshVideoFile(id: item.id, name: item.name)
                else { throw LibraryExportError.refused }
                lease = video
                url = try linkAttachmentTempFile(
                    source: video.url, name: item.name, kind: item.attachmentKind
                )
            } else {
                guard let data = await loader.freshBytes(id: item.id)
                else { throw LibraryExportError.refused }
                url = try writeAttachmentTempFile(
                    data: data, name: item.name, kind: item.attachmentKind
                )
            }
            guard !Task.isCancelled else {
                removeAttachmentTempFile(url)
                lease?.release()
                return .unavailable
            }
            videoLease = lease
            stagedURL = url
            return .staged(url)
        } catch LibraryExportError.refused {
            lease?.release()
            discard()
            loader.revoke(id: item.id)
            return .refused
        } catch {
            // Local staging failure is not deletion: stay open.
            lease?.release()
            discard()
            return .unavailable
        }
    }

    /// Drops the stage and lease, as on close or refusal.
    func discard() {
        if let stagedURL { removeAttachmentTempFile(stagedURL) }
        stagedURL = nil
        videoLease?.release()
        videoLease = nil
    }
}

private enum LibraryExportError: Error {
    case refused
}

/// How one Save to Photos ended (task 893 review).
enum LibraryPhotosSaveOutcome {
    case saved
    /// Photos access was not granted; nothing was fetched.
    case denied
    /// The detail closed or moved on while the system prompt was
    /// up; nothing was fetched.
    case noLongerCurrent
    /// The export recheck refused or could not stage; it already
    /// said so (inline error or caption).
    case unavailable
    case failed
}

/// Save to Photos in the only safe order (task 893 review):
/// Photos authorization first, then the same detail/item still
/// current, then the fresh export fetch right before the save.
/// Staging first would hold kept bytes across the system prompt,
/// and a deletion or unpair during it could still be saved.
@MainActor
func runLibraryPhotosSave(
    authorize: () async -> Bool,
    isCurrent: () -> Bool,
    prepare: () async -> URL?,
    save: (URL) async -> Bool
) async -> LibraryPhotosSaveOutcome {
    guard await authorize() else { return .denied }
    guard isCurrent() else { return .noLongerCurrent }
    guard let url = await prepare() else { return .unavailable }
    guard isCurrent() else { return .noLongerCurrent }
    return await save(url) ? .saved : .failed
}

/// One staged file for a viewer's share sheet (task 923),
/// with the immutable capture the sheet body holds and names
/// at dismissal (task 961). The sheet's identity is the
/// capture's, minted per presentation, not the file path.
struct LibraryShareItem: Identifiable {
    let url: URL
    let capture: LibrarySheetCapture
    var id: UUID { capture.sheetID }
}

/// Caption when an export could not stage (tasks 893, 923).
var libraryExportUnavailableText: String {
    String(localized: "Could not load this item. Try again.", table: "Library", bundle: .module)
}

/// A library-opened viewer's Share/Save route (task 923): the
/// detail's preparer rechecks instead of acting on kept bytes.
/// Refusal clears and closes the viewer and tells the detail;
/// unavailable captions and stays. Chat viewers get nil.
///
/// Every presentation carries its own identity, and every action
/// captures it at the tap and rechecks it after authorization and
/// the fetch, before any effect or UI: an action started in a
/// presentation that closed (and perhaps reopened) does nothing
/// in the new one — no share sheet, no caption, no refusal close.
@MainActor
@Observable
final class LibraryViewerExport {
    let exporter: LibraryExportPreparer
    /// Set by the detail, which owns the refusal flag.
    var onRefused: () -> Void
    private(set) var caption: String?
    #if os(iOS)
        private(set) var shareItem: LibraryShareItem?
    #else
        @ObservationIgnored var shareAnchor: NSView?
    #endif
    /// The live presentation's identity; nil once closed for
    /// good, armed behind a dismissed sheet until the return
    /// or the reopen decides (task 958).
    @ObservationIgnored private(set) var presentation: UUID? = UUID()
    /// Disappeared behind its share sheet; next event tells.
    @ObservationIgnored private var closedBehindShareSheet = false
    /// Sheet dismissed first: a later disappear is real.
    @ObservationIgnored private var sheetDismissedFirst = false
    /// Sheet dismissed behind the viewer (958): identity armed,
    /// actions inert until the return or the reopen decides.
    @ObservationIgnored private var dismissedBehindSheet = false

    var isGone: Bool { presentation == nil }

    /// True only for the presentation that is live now and
    /// not armed behind a dismissed sheet (task 958).
    func isCurrent(_ action: UUID?) -> Bool {
        action != nil && action == presentation && !dismissedBehindSheet
    }

    init(exporter: LibraryExportPreparer, onRefused: @escaping () -> Void) {
        self.exporter = exporter
        self.onRefused = onRefused
    }

    var isPreparing: Bool { exporter.isPreparing }

    /// The viewer disappeared: no sheet up, or the sheet already
    /// dismissed, is a real close and the identity dies.
    func viewerDisappeared(shareSheetUp: Bool) {
        if shareSheetUp, !sheetDismissedFirst {
            closedBehindShareSheet = true
        } else {
            closedBehindShareSheet = false
            sheetDismissedFirst = false
            dismissedBehindSheet = false
            presentation = nil
        }
    }

    /// The viewer (re)opened, saying the identity it holds
    /// (task 958): a return from behind its sheet or a cover
    /// keeps it, either modal order; a fresh presentation
    /// holds none and mints. Returns the held identity.
    @discardableResult
    func viewerAppeared(known: UUID? = nil) -> UUID {
        sheetDismissedFirst = false
        if let known, known == presentation {
            closedBehindShareSheet = false
            dismissedBehindSheet = false
            return known
        }
        let fresh = UUID()
        presentation = fresh
        caption = nil
        closedBehindShareSheet = false
        dismissedBehindSheet = false
        #if os(iOS)
            shareItem = nil
        #endif
        return fresh
    }

    /// Sheet dismissed, naming its immutable capture (task
    /// 961): a capture that is not the registered sheet's is
    /// inert, so an old sheet's late dismissal cannot dismiss
    /// a newer sheet. The view's registry gates first; this
    /// keeps the model authoritative across viewer instances.
    func shareSheetDismissed(_ capture: LibrarySheetCapture) {
        #if os(iOS)
            guard shareItem?.capture == capture else { return }
        #endif
        shareSheetDismissed(presentation: capture.presentation)
    }

    /// Sheet dismissed, naming the identity captured at show
    /// (task 958): another presentation's dismissal is inert;
    /// behind the sheet this arms the close, undecided.
    func shareSheetDismissed(presentation sheet: UUID?) {
        guard isCurrent(sheet) else { return }
        if closedBehindShareSheet {
            // Armed, not decided: identity stays until the
            // return keeps it or the reopen replaces it.
            closedBehindShareSheet = false
            dismissedBehindSheet = true
        } else {
            sheetDismissedFirst = true
        }
        #if os(iOS)
            shareItem = nil
        #endif
    }

    func clearCaption() { caption = nil }

    /// Share tap with the identity captured at the tap (954);
    /// video releases playback first, reloads after.
    func share(presentation action: UUID?,
               releasePlayback: () -> Void = {}, reload: () -> Void = {},
               clear: () -> Void, dismiss: () -> Void) async {
        guard isCurrent(action), !isPreparing else { return }
        caption = nil
        releasePlayback()
        switch await recheck(action: action, clear: clear, dismiss: dismiss) {
        case .staged(let url) where isCurrent(action):
            sheetDismissedFirst = false
            dismissedBehindSheet = false
            #if os(iOS)
                shareItem = LibraryShareItem(
                    url: url, capture: LibrarySheetCapture(presentation: action))
            #else
                guard let shareAnchor else {
                    showCaption(libraryExportUnavailableText)
                    return reload()
                }
                NSSharingServicePicker(items: [url]).show(
                    relativeTo: shareAnchor.bounds, of: shareAnchor, preferredEdge: .minY)
            #endif
            if isCurrent(action) { reload() }
        case .unavailable:
            if isCurrent(action) { reload() }
        case .staged, .refused:
            break // Stale action, or the viewer is closing; no reload.
        }
    }

    /// Save's recheck for the presentation that tapped Save:
    /// staged URL, or nil (already said so, or no longer current).
    func prepareForSave(
        presentation action: UUID?, clear: () -> Void, dismiss: () -> Void
    ) async -> URL? {
        guard isCurrent(action) else { return nil }
        if case .staged(let url) = await recheck(
            action: action, clear: clear, dismiss: dismiss
        ), isCurrent(action) {
            // Save panel about to show: clear dismissal flags.
            sheetDismissedFirst = false
            dismissedBehindSheet = false
            return url
        }
        return nil
    }

    /// The recheck with its refusal/unavailable side effects,
    /// applied only while the action's presentation is live.
    private func recheck(
        action: UUID?, clear: () -> Void, dismiss: () -> Void
    ) async -> LibraryExportOutcome {
        let outcome = await exporter.prepare()
        guard isCurrent(action) else {
            if case .staged(let url) = outcome { discardStage(url) }
            return .unavailable
        }
        switch outcome {
        case .refused:
            caption = nil
            clear()
            onRefused()
            dismiss()
        case .unavailable:
            showCaption(libraryExportUnavailableText)
        case .staged:
            break
        }
        return outcome
    }

    private func discardStage(_ url: URL) {
        if exporter.stagedURL == url { exporter.discard() }
    }

    private func showCaption(_ text: String) {
        caption = text
        AccessibilityNotification.Announcement(text).post()
    }
}

/// The viewers' library Share button (task 923), spinner while
/// the recheck runs, as the chat viewers draw theirs.
struct LibraryViewerShareButton: View {
    let export: LibraryViewerExport
    let identifier: String
    let isDisabled: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if export.isPreparing {
                    ProgressView().controlSize(.small).tint(MaxTheme.ColorToken.cardText.color)
                } else {
                    MaxIcon.share.view(size: 20)
                }
                Text(localized("Share", table: "Chat")).font(MaxTheme.TextStyle.body.font)
            }
            .foregroundStyle(MaxTheme.ColorToken.cardText.color)
            .padding(.horizontal, 8)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .disabled(isDisabled || export.isPreparing)
        .accessibilityIdentifier(identifier)
        #if os(macOS)
            .background { LibraryShareAnchor { export.shareAnchor = $0 } }
        #endif
    }
}
