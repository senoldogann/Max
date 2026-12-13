import AppKit
import MaxKit
import Observation
import SwiftUI

/// The panel the quick-ask shortcut opens.
///
/// It is a floating, non-activating panel: it shows over the owner's current
/// app on every Space, full-screen ones included, and a click on it never
/// brings Max's windows forward. Typing still needs the app to be active, so
/// `show` activates Max, and `hide` gives the app that had the keyboard its
/// focus back. That app is remembered when the panel opens, not when it
/// closes, so nothing the owner clicks meanwhile can change where focus
/// returns.
@MainActor
final class QuickAskPanel: NSObject, NSWindowDelegate {
    private let panel: QuickAskPanelWindow
    private let model: QuickAskModel

    /// The app that was frontmost when the panel opened.
    private weak var previousApp: NSRunningApplication?

    init(sink: QuickAskSink) {
        let model = QuickAskModel(sink: sink)
        let hosting = NSHostingController(rootView: QuickAskPanelView(model: model))
        hosting.sizingOptions = []
        panel = QuickAskPanelWindow(
            contentRect: NSRect(origin: .zero, size: Self.contentSize),
            styleMask: [.titled, .fullSizeContentView, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.contentViewController = hosting
        panel.titlebarAppearsTransparent = true
        panel.titleVisibility = .hidden
        panel.level = .floating
        panel.isFloatingPanel = true
        panel.becomesKeyOnlyIfNeeded = false
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        self.model = model
        super.init()
        panel.delegate = self
        model.onClose = { [weak self] in self?.hide() }
        panel.onCancel = { [weak self] in self?.hide() }
    }

    /// The size the panel opens at, the same one the placement math uses.
    static var contentSize: NSSize {
        NSSize(width: QuickAskPlacement.panelSize.width, height: QuickAskPlacement.panelSize.height)
    }

    /// True while the panel is on screen.
    var isVisible: Bool {
        panel.isVisible
    }

    /// Opens the panel on the screen holding the mouse, with the field ready
    /// to take a question.
    func show(shortcut: QuickAskShortcut) {
        previousApp = NSWorkspace.shared.frontmostApplication
        model.prepare(shortcut: shortcut)
        if let frame = quickAskPanelFrame(screens: Self.screens(), mouse: Self.mouseLocation()) {
            panel.setFrame(
                NSRect(x: frame.x, y: frame.y, width: frame.width, height: frame.height),
                display: false
            )
        }
        panel.orderFrontRegardless()
        NSApp.activate()
        panel.makeKey()
    }

    /// Closes the panel and gives the keyboard back to the app that had it.
    func hide() {
        dismiss(restoringFocus: true)
    }

    /// Closes the panel, and returns the keyboard to the app that had it only
    /// when Max closed the panel. When the owner clicked another app the
    /// panel steps aside and leaves that app where it is.
    private func dismiss(restoringFocus: Bool) {
        panel.orderOut(nil)
        if restoringFocus, let previousApp,
            previousApp.bundleIdentifier != Bundle.main.bundleIdentifier
        {
            _ = previousApp.activate()
        }
        previousApp = nil
    }

    /// A click outside the panel puts it away, so it never floats over an app
    /// the owner moved on to.
    func windowDidResignKey(_ notification: Notification) {
        guard panel.isVisible else { return }
        dismiss(restoringFocus: false)
    }

    /// Every screen, in AppKit's coordinates, as the placement math reads it.
    static func screens() -> [QuickAskScreen] {
        NSScreen.screens.map { screen in
            QuickAskScreen(
                frame: quickAskRect(screen.frame),
                visibleFrame: quickAskRect(screen.visibleFrame)
            )
        }
    }

    private static func quickAskRect(_ rect: NSRect) -> QuickAskRect {
        QuickAskRect(
            x: rect.origin.x, y: rect.origin.y, width: rect.size.width, height: rect.size.height
        )
    }

    /// The mouse's place, which decides the screen the panel opens on.
    private static func mouseLocation() -> QuickAskPoint {
        let point = NSEvent.mouseLocation
        return QuickAskPoint(x: point.x, y: point.y)
    }
}

/// The panel window itself: it can be key, so the field takes typing, and
/// Escape closes it even when the field is empty.
private final class QuickAskPanelWindow: NSPanel {
    var onCancel: (@MainActor () -> Void)?

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    override func cancelOperation(_ sender: Any?) {
        onCancel?()
    }
}

/// What the panel holds while it is open: the question being typed, and the
/// shortcut that opened it.
@MainActor
@Observable
final class QuickAskModel {
    /// The typed text, never longer than one question may hold.
    var text = ""
    /// The shortcut to show in the panel's corner.
    private(set) var shortcutDisplay = QuickAskShortcut.standard.display
    /// Called when the panel should close.
    @ObservationIgnored var onClose: (@MainActor () -> Void)?

    private let sink: QuickAskSink

    init(sink: QuickAskSink) {
        self.sink = sink
    }

    /// The draft the text makes.
    var draft: QuickAskDraft {
        QuickAskDraft(text: text)
    }

    var canSubmit: Bool {
        draft.canSubmit
    }

    /// Empties the panel for a new question.
    func prepare(shortcut: QuickAskShortcut) {
        text = ""
        shortcutDisplay = shortcut.display
    }

    /// Hands the question to the sink and closes the panel. An empty or
    /// whitespace-only draft is not a question and does nothing.
    func submit() {
        guard let submission = draft.submission() else { return }
        text = ""
        onClose?()
        Task { await sink.submit(submission) }
    }

    /// Closes the panel and throws the draft away.
    func cancel() {
        text = ""
        onClose?()
    }
}

/// The panel's content: the question field, the shortcut that opened it and
/// two ways out.
private struct QuickAskPanelView: View {
    @Bindable var model: QuickAskModel
    @FocusState private var fieldFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                MaxIcon.chat.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.text("Quick ask", style: .rowTitle)
                Spacer(minLength: 0)
                MaxTheme.verbatim(model.shortcutDisplay, style: .caption)
            }
            TextField(
                "Ask Max anything",
                text: $model.text,
                prompt: MaxTheme.text("Ask Max anything", style: .body, color: .textTertiary)
            )
            .textFieldStyle(.plain)
            .font(.body)
            .focused($fieldFocused)
            .accessibilityIdentifier("quick-ask-field")
            HStack(spacing: 8) {
                MaxTheme.text("Command-Return sends.", style: .caption)
                Spacer(minLength: 0)
                Button("Cancel") {
                    model.cancel()
                }
                .keyboardShortcut(.cancelAction)
                Button("Ask") {
                    model.submit()
                }
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(!model.canSubmit)
                .accessibilityIdentifier("quick-ask-submit")
            }
        }
        .padding(20)
        .frame(
            width: QuickAskPlacement.panelSize.width,
            height: QuickAskPlacement.panelSize.height,
            alignment: .topLeading
        )
        .background(MaxTheme.ColorToken.background.color)
        // The window is clear, so the panel's own corners and shadow come
        // from the content.
        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        .onAppear { fieldFocused = true }
    }
}
