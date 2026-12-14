import SwiftUI

/// Browser lesson controls on the Mac; an iPhone has only the status.
public struct BrowserTeachView: View {
    private let client: MaxClient
    @State private var available = false
    /// The version answer that listed `browser_teach`; every request passes it.
    @State private var engine: VersionOut?
    @State private var lesson: BrowserTeachState?
    @State private var working = false
    @State private var revision = 0
    @State private var name = ""
    @State private var problem: String?
    @State private var savedName: String?
    @Environment(\.scenePhase) private var scenePhase

    public init(client: MaxClient) {
        self.client = client
    }

    public var body: some View {
        Group {
            if available {
                VStack(alignment: .leading, spacing: 8) {
                    Label { Text(localized("Teach a browser action")) } icon: {
                        MaxIcon.globe.view(size: 16)
                    }
                    .font(.headline)
                    if let lesson {
                        Text(stateLabel(lesson))
                            .font(.subheadline)
                            .accessibilityIdentifier("browser-teach-state")
                        #if os(macOS)
                        controls(lesson)
                            .disabled(working)
                        if working {
                            ProgressView().controlSize(.small)
                        }
                        #else
                        if lesson.phase != nil {
                            Text(localized("Continue on your Mac to review or end this lesson."))
                                .font(.caption)
                        }
                        #endif
                    }
                    if let savedName {
                        Text(localized("Saved browser action: \(savedName)"))
                            .font(.caption)
                            .accessibilityIdentifier("browser-teach-saved")
                    }
                    if let message = problem {
                        Text(verbatim: message).font(.caption)
                        Button {
                            problem = nil
                            Task { await refresh() }
                        } label: {
                            Text(localized("Try again"))
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card)
                )
                .accessibilityIdentifier("browser-teach-panel")
            }
        }
        .task(id: scenePhase) {
            guard scenePhase == .active else { return }
            await watch()
        }
    }

    private func stateLabel(_ lesson: BrowserTeachState) -> LocalizedStringResource {
        switch lesson.phase {
        case .recording:
            localized("Recording steps: \(lesson.steps)")
        case .review:
            localized("Recording stopped. Review the steps before saving.")
        case .unsupported:
            localized("This lesson stopped without saving.")
        case nil:
            #if os(macOS)
            localized("Show Max what to click in a separate Chrome tab. Form filling is not supported.")
            #else
            localized("Start a browser lesson on your Mac.")
            #endif
        }
    }

    #if os(macOS)
    @ViewBuilder
    private func controls(_ lesson: BrowserTeachState) -> some View {
        if let id = lesson.lessonID {
            switch lesson.phase {
            case .recording:
                Button {
                    Task { await change { try await client.stopBrowserTeach(lessonID: id, engine: $0) } }
                } label: {
                    Text(localized("Stop recording"))
                }
                .accessibilityIdentifier("browser-teach-stop")
            case .review:
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(lesson.review.enumerated()), id: \.offset) { _, step in
                            Text(step == "type" ? localized("Filled a field") : localized("Clicked a control"))
                                .font(.caption)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 112)
                .accessibilityIdentifier("browser-teach-review")
                TextField(localized("Action name"), text: $name)
                    .accessibilityIdentifier("browser-teach-name")
                Text(localized("Use up to 48 lowercase letters, numbers, hyphens or underscores."))
                    .font(.caption)
                Button {
                    let chosen = name
                    Task {
                        await change(saved: chosen) {
                            try await client.saveBrowserTeach(lessonID: id, name: chosen, engine: $0)
                        }
                    }
                } label: {
                    Text(localized("Save action"))
                }
                .disabled(!browserTeachNameIsValid(name))
                .accessibilityIdentifier("browser-teach-save")
            case .unsupported:
                Text(unsupportedLabel(lesson.issue)).font(.caption)
            case nil:
                EmptyView()
            }
            Button(role: .destructive) {
                Task { await change { try await client.discardBrowserTeach(lessonID: id, engine: $0) } }
            } label: {
                Text(localized("Discard recording"))
            }
            .accessibilityIdentifier("browser-teach-discard")
        } else {
            Button {
                name = ""
                Task { await change { try await client.startBrowserTeach(engine: $0) } }
            } label: {
                Text(localized("Start recording"))
            }
            .accessibilityIdentifier("browser-teach-start")
        }
    }
    #endif

    private func unsupportedLabel(_ issue: String?) -> LocalizedStringResource {
        switch issue {
        case "sensitive": localized("A sensitive field isn’t teachable.")
        case "upload": localized("A file upload isn’t teachable.")
        case "popup", "address": localized("The lesson moved outside its starting page.")
        case "limit": localized("The lesson reached its recording limit.")
        case "empty": localized("There were no supported steps to save.")
        default: localized("Max couldn’t identify a step safely.")
        }
    }

    private func watch() async {
        do {
            let info = try await client.serverInfo()
            engine = info
            available = info.supports(.browserTeach)
        } catch {
            // No feature advertisement means the panel cannot offer its controls.
            engine = nil
            available = false
        }
        guard available else { return }
        while !Task.isCancelled {
            await refresh()
            do {
                try await Task.sleep(for: .seconds(2))
            } catch {
                return
            }
        }
    }

    private func refresh() async {
        guard !working else { return }
        let startedAt = revision
        do {
            let state = try await withEngine { try await client.browserTeachState(engine: $0) }
            guard !Task.isCancelled, startedAt == revision, !working else { return }
            lesson = state
        } catch {
            guard !Task.isCancelled, startedAt == revision, !working else { return }
            problem = ownerFacingErrorText(for: error)
        }
    }

    /// Runs `call` with the stored version answer; without one, it throws
    /// the missing capability and sends nothing.
    private func withEngine(
        _ call: (VersionOut) async throws -> BrowserTeachState
    ) async throws -> BrowserTeachState {
        guard let engine else {
            throw EngineCapabilityMissing(capability: EngineFeature.browserTeach.rawValue)
        }
        return try await call(engine)
    }

    private func change(
        saved: String? = nil, _ action: (VersionOut) async throws -> BrowserTeachState
    ) async {
        guard !working else { return }
        working = true
        revision += 1
        defer { working = false }
        problem = nil
        savedName = nil
        do {
            lesson = try await withEngine(action)
            savedName = saved
        } catch {
            problem = ownerFacingErrorText(for: error)
        }
    }
}

func browserTeachNameIsValid(_ name: String) -> Bool {
    name.wholeMatch(of: /[a-z0-9][a-z0-9_-]{0,47}/) != nil
}
