import AppKit
import MaxKit
import Observation
import SwiftUI

/// Settings → Quick ask: the shortcut that opens the panel, and a way to
/// record a different one.
struct QuickAskSettingsPane: View {
    let controller: QuickAskController
    @State private var recorder = QuickAskShortcutRecorder()

    var body: some View {
        Form {
            Section {
                LabeledContent {
                    HStack(spacing: 8) {
                        MaxTheme.verbatim(
                            recorder.isRecording
                                ? "Press a key combination…" : controller.shortcut.display,
                            style: .code
                        )
                        .accessibilityIdentifier("quick-ask-shortcut")
                        Button(recorder.isRecording ? "Stop" : "Change") {
                            recorder.toggle { shortcut in
                                controller.store.shortcut = shortcut
                                controller.start()
                            }
                        }
                        .maxPointerCursor()
                        .accessibilityIdentifier("quick-ask-shortcut-change")
                    }
                } label: {
                    Text("Shortcut")
                }
                if let errorText = recorder.errorText {
                    MaxTheme.verbatim(errorText, style: .caption, color: .destructiveText)
                        .accessibilityIdentifier("quick-ask-shortcut-error")
                }
                if !controller.isInstalled {
                    MaxTheme.text(
                        "Another app already uses this shortcut. Choose a different one.",
                        style: .caption, color: .destructiveText
                    )
                    .accessibilityIdentifier("quick-ask-shortcut-taken")
                }
                Button("Use Option-Command-Space") {
                    controller.store.reset()
                    controller.start()
                }
                .maxPointerCursor()
                .disabled(controller.shortcut == .standard)
            } footer: {
                MaxTheme.text(
                    "The shortcut opens the quick-ask panel from any app, over the one you are using.",
                    style: .caption
                )
            }
        }
        .formStyle(.grouped)
        .onDisappear { recorder.stop() }
    }
}

/// Records the next key combination the owner presses in Settings.
///
/// One local key monitor does the work: while the recorder listens it takes
/// every key press in this window, refuses a combination the system could
/// not register, and keeps listening so the owner can try again. Escape
/// cancels without changing anything.
@MainActor
@Observable
final class QuickAskShortcutRecorder {
    /// True while the next key press becomes the shortcut.
    private(set) var isRecording = false
    /// Why the last combination was refused, under the row.
    private(set) var errorText: String?

    private var monitor: Any?

    /// Starts listening, or cancels when it already listens.
    func toggle(_ onShortcut: @escaping @MainActor (QuickAskShortcut) -> Void) {
        if isRecording {
            stop()
        } else {
            start(onShortcut)
        }
    }

    /// Starts listening for one key combination.
    func start(_ onShortcut: @escaping @MainActor (QuickAskShortcut) -> Void) {
        guard !isRecording else { return }
        isRecording = true
        errorText = nil
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown]) { [weak self] event in
            guard let self else { return event }
            if self.handle(event, onShortcut: onShortcut) {
                return nil
            }
            return event
        }
    }

    /// Stops listening and keeps whatever shortcut is stored.
    func stop() {
        if let monitor {
            NSEvent.removeMonitor(monitor)
        }
        monitor = nil
        isRecording = false
    }

    /// True when the press was used: Escape cancels, and every other key is
    /// tried as a shortcut, so a refusal can say why.
    private func handle(
        _ event: NSEvent, onShortcut: @escaping @MainActor (QuickAskShortcut) -> Void
    ) -> Bool {
        if event.keyCode == UInt16(QuickAskKeyName.escapeKeyCode) {
            stop()
            return true
        }
        do {
            let shortcut = try QuickAskShortcut(
                keyCode: UInt32(event.keyCode), modifiers: quickAskModifiers(event.modifierFlags)
            )
            stop()
            errorText = nil
            onShortcut(shortcut)
        } catch let error as QuickAskShortcutError {
            errorText = quickAskRefusalText(error)
        } catch {
            errorText = nil
        }
        return true
    }
}

/// The sentence under the recorder for a combination it refused.
func quickAskRefusalText(_ error: QuickAskShortcutError) -> String {
    switch error {
    case .unsupportedKey:
        return String(localized: "Press a letter, a number, a function key or Space.")
    case .missingModifier:
        return String(localized: "Add Command, Option or Control to the key.")
    case .shiftOnly:
        return String(localized: "Shift alone is typing. Add Command, Option or Control.")
    }
}

/// The shortcut modifiers a key event carries.
private func quickAskModifiers(_ flags: NSEvent.ModifierFlags) -> QuickAskShortcut.Modifiers {
    var modifiers: QuickAskShortcut.Modifiers = []
    if flags.contains(.command) { modifiers.insert(.command) }
    if flags.contains(.option) { modifiers.insert(.option) }
    if flags.contains(.control) { modifiers.insert(.control) }
    if flags.contains(.shift) { modifiers.insert(.shift) }
    return modifiers
}
