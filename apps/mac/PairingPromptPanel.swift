import AppKit
import MaxKit
import SwiftUI

/// A floating, non-modal panel that asks the owner whether a device may
/// pair, or tells them a request lapsed.
///
/// It has no close button: a question is answered with Pair or Don't pair,
/// and notices with OK. It floats above other apps' windows on every Space,
/// full-screen ones included, so a request is seen even while Max is in the
/// background, and it never blocks the main run loop the way
/// `NSAlert.runModal` would. It is brought forward without becoming key:
/// keystrokes meant for another window never reach its buttons, and Pair
/// has no keyboard shortcut, so approving takes a deliberate click.
@MainActor
final class PairingPromptPanel {
    private let panel: NSPanel

    init(notifier: PairingNotifier) {
        let hosting = NSHostingController(rootView: PairingPromptView(notifier: notifier))
        hosting.sizingOptions = [.preferredContentSize]
        panel = NSPanel(contentViewController: hosting)
        panel.styleMask = [.titled, .fullSizeContentView]
        panel.titlebarAppearsTransparent = true
        panel.titleVisibility = .hidden
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isReleasedWhenClosed = false
        panel.center()
    }

    /// Brings the panel to the front without taking keyboard focus, after
    /// unhiding Max when the owner hid it.
    func present() {
        if NSApp.isHidden {
            NSApp.unhideWithoutActivation()
        }
        panel.orderFrontRegardless()
    }

    func close() {
        panel.orderOut(nil)
    }
}

/// The panel's content: the question for the device on screen, with a live
/// countdown to maxd's deadline, and any notice under it.
private struct PairingPromptView: View {
    let notifier: PairingNotifier
    @Environment(\.locale) private var locale

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let device = notifier.prompt.asking {
                question(for: device)
            }
            if !notifier.notices.isEmpty {
                noticeRows(notifier.notices)
            }
        }
        .padding(24)
        .frame(width: 400, alignment: .leading)
        .background(MaxTheme.ColorToken.background.color)
    }

    private func question(for device: PendingDevice) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            MaxIcon.smartphone.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(
                String(format: String(localized: "Pair “%@”?"), device.name), style: .rowTitle
            )
            if let login = device.tailscaleLogin, !login.isEmpty {
                MaxTheme.verbatim(
                    String(format: String(localized: "Tailscale reports this login: %@"), login),
                    style: .rowSubtitle
                )
                .textSelection(.enabled)
            }
            MaxTheme.text(
                "This device will be able to use Max with your accounts.", style: .rowSubtitle
            )
            TimelineView(.periodic(from: .now, by: 1)) { context in
                MaxTheme.verbatim(
                    pairingCountdownText(expiresAt: device.expiresAt, now: context.date, locale: locale),
                    style: .caption
                )
            }
            HStack(spacing: 12) {
                Spacer(minLength: 0)
                if notifier.decidingID != nil {
                    ProgressView().controlSize(.small)
                }
                Button("Don't pair") { answer(allow: false) }
                Button("Pair") { answer(allow: true) }
            }
            .disabled(notifier.decidingID != nil)
        }
    }

    private func noticeRows(_ notices: [PairingNotice]) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(notices) { notice in
                    MaxTheme.verbatim(notice.text, style: .rowSubtitle)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            Button("OK") { notifier.dismissNotices() }
        }
    }

    private func answer(allow: Bool) {
        Task { await notifier.decide(allow: allow) }
    }
}
