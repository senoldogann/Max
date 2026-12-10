import AppKit
import MaxKit
import SwiftUI

/// The menu bar window: the status line, the way into the app, and the kill switch.
///
/// While the window is open it polls `GET /v1/runs/active` every 3 s. The task
/// starts when the view appears and is cancelled when the window closes, so a
/// closed menu sends no traffic; that is why this polls instead of running a
/// timer for the life of the app.
struct MaxMenuBar: View {
    @Bindable var session: MenuBarSession
    @Binding var showInspector: Bool
    @Binding var inspectorPanel: InspectorPanel

    @Environment(\.openWindow) private var openWindow
    @State private var confirmingStop = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            statusLine
            if let errorText = session.errorText {
                MaxTheme.text(errorText, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            Button {
                openMainWindow()
            } label: {
                Label("Open Max", systemImage: "macwindow")
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Button {
                inspectorPanel = .live
                showInspector = true
                openMainWindow()
            } label: {
                Label("Show live view", systemImage: "sidebar.trailing")
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            Button("Stop everything", role: .destructive) {
                confirmingStop = true
            }
            .disabled(!session.status.hasRuns || session.isStopping)
            if let resultText = session.resultText {
                MaxTheme.text(resultText, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(width: 260, alignment: .leading)
        .task { await poll() }
        .alert("Stop every run?", isPresented: $confirmingStop) {
            Button("Stop everything", role: .destructive) {
                Task { await session.stopEverything() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Every run in flight stops at once. This cannot be undone.")
        }
    }

    private var statusLine: some View {
        HStack(spacing: 8) {
            session.status.icon.image
                .frame(width: 16, height: 16)
                .foregroundStyle(session.status.tint.color)
            MaxTheme.text(session.status.title, style: .rowTitle, color: session.status.tint)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(session.status.title)
    }

    /// Polls while the window is open, then stops when the view goes away.
    private func poll() async {
        while !Task.isCancelled {
            await session.refresh()
            try? await Task.sleep(for: .seconds(3))
        }
    }

    private func openMainWindow() {
        openWindow(id: "main")
        NSApp.activate()
    }
}
