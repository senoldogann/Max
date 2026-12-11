import MaxKit
import SwiftUI

/// The confirmation after a problem report is sent: delivered to
/// the Mac, saved in the outbox until Max is reachable, or saved
/// but refused by Max. The center puts it up when a send returns
/// and takes it down after a few seconds; the roots overlay it, so
/// it shows over the chat the sheet dismisses onto, and over the
/// pairing screen alike.
struct IOSReportToast: Identifiable {
    enum Kind {
        case sent
        case queued
        case notAccepted
    }

    let id: UUID
    let kind: Kind

    /// What one send's result tells the owner. A report still
    /// waiting (offline, repairing, an older Mac, a full store) will
    /// go on its own; a failed or unreadable entry will not, so it
    /// never claims it will be sent.
    static func kind(for result: ReportSendResult) -> Kind {
        switch result {
        case .delivered:
            return .sent
        case .queued(.failed), .queued(.unreadable):
            return .notAccepted
        case .queued:
            return .queued
        }
    }
}

/// Where the main chrome ends on screen, in global points, so the
/// report toast floats under the avatar's name pill instead of over
/// the avatar and the corner circles. The chrome writes it while it
/// is on screen; zero means no chrome (the pairing screen), where the
/// toast keeps to the top of the safe area.
@MainActor
@Observable
final class ReportToastAnchor {
    var chromeBottom: CGFloat = 0
}

extension View {
    /// Floats the report confirmation at the top while the center
    /// holds one, clear of the composer and the tab bar: under the
    /// main chrome when the anchor knows where it ends, else under
    /// the status bar. Nil anchor: a root without a chrome.
    func reportToast(_ toast: IOSReportToast?, anchor: ReportToastAnchor?) -> some View {
        overlay(alignment: .top) {
            ReportToastLayer(toast: toast, anchor: anchor)
        }
    }
}

/// The overlay's content, its own view so only it reads the anchor:
/// the root does not redraw when the chrome reports where it ends.
private struct ReportToastLayer: View {
    let toast: IOSReportToast?
    let anchor: ReportToastAnchor?

    var body: some View {
        ZStack(alignment: .top) {
            if let toast {
                placed(ReportToastView(toast: toast))
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.snappy(duration: 0.28), value: toast?.id)
    }

    /// Under the chrome, measured from the top of the screen, with
    /// room for the status line that can grow under the name pill;
    /// without a chrome, 8 pt under the status bar.
    @ViewBuilder
    private func placed(_ view: ReportToastView) -> some View {
        if let chromeBottom = anchor?.chromeBottom, chromeBottom > 0 {
            view
                .padding(.top, chromeBottom + ReportToastView.chromeGap)
                .ignoresSafeArea(.container, edges: .top)
        } else {
            view.padding(.top, 8)
        }
    }
}

/// One toast: a floating capsule drawn like the chrome circles (a
/// `surface` fill, a hairline border and a soft shadow) with one
/// outline icon and one line of text.
private struct ReportToastView: View {
    let toast: IOSReportToast

    /// The gap between the chrome and the toast: clear of the status
    /// line ("Bağlı değil") that grows under the name pill.
    static let chromeGap: CGFloat = 16

    var body: some View {
        HStack(spacing: 10) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.text(message, style: .body)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .shadow(
            color: .black.opacity(MaxTheme.Shadow.circleOpacity),
            radius: MaxTheme.Shadow.circleRadius,
            y: MaxTheme.Shadow.circleY
        )
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("report-toast")
        .onAppear {
            AccessibilityNotification.Announcement(String(localized: message)).post()
        }
    }

    private var icon: MaxIcon {
        switch toast.kind {
        case .sent: return .check
        case .queued: return .clock
        case .notAccepted: return .alert
        }
    }

    private var message: LocalizedStringResource {
        switch toast.kind {
        case .sent:
            return "Report sent"
        case .queued:
            return "Report saved; it will be sent when Max is reachable"
        case .notAccepted:
            return "Report saved, but Max on your Mac didn’t accept it"
        }
    }
}
