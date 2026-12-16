import SwiftUI
import UniformTypeIdentifiers

/// Settings → Privacy, the same screen on iPhone and Mac: the counts of
/// what Max keeps, a download of everything as one zip, and the erase.
///
/// The erase takes two steps everywhere: the owner types the word `erase`,
/// then confirms. The Mac's confirmation is its own alert; the phone adds a
/// Face ID or Touch ID prompt, because a paired device signs a device proof
/// over the erase (`docs/privacy.md`). A failed erase says what happened and
/// leaves the typed word in place, so nothing has to be retyped after a
/// cancelled prompt.
public struct PrivacyScreen: View {

    let client: MaxClient
    let surface: PrivacySurface
    /// Called after a successful erase; the phone uses it to unpair itself,
    /// because the engine revoked its token in the same call.
    let onErased: () -> Void

    @Environment(\.locale) var locale
    @State var summary: PrivacySummary?
    /// The version answer the page loaded with; every privacy route is
    /// guarded by its `data_export` feature (task 526).
    @State var engine: VersionOut?
    @State var failure: String?
    @State var isLoading = false
    @State var notice: String?
    @State var typedConfirmation = ""
    @State var isErasing = false
    @State var isExporting = false
    @State var isConfirmingErase = false
    /// The partial-erase warning waiting for the owner's acknowledgement;
    /// `onErased` runs only once it is acknowledged, so the warning is
    /// never dismissed unseen with the screen that shows it.
    @State var partialEraseWarning: String?
    /// The Chrome history tick and snapshot; nil on an engine without
    /// `chrome_history`, which hides the section (task 678).
    @State var chromeHistory: ChromeHistoryStatus?
    @State var isChangingChromeHistory = false
    @State var isImportingChromeHistory = false
    @State var isDeletingChromeHistory = false
    @State var isConfirmingChromeHistoryDelete = false
    @State var archive = PrivacyArchiveDocument(data: Data())
    @State var archiveName = ""
    @State var showsExporter = false
    /// The location opt-in (task 460) as the engine stored it; nil
    /// while unknown or on an engine without `turn_location`, when the
    /// section does not show.
    @State var turnLocationEnabled: Bool?

    let keyStore: DeviceProofKeyStore
    let proofFlow: DeviceProofFlow

    public init(client: MaxClient, surface: PrivacySurface, onErased: @escaping () -> Void) {
        self.client = client
        self.surface = surface
        self.onErased = onErased
        let keyStore = DeviceProofKeyStore()
        self.keyStore = keyStore
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: keyStore)
    }

    public var body: some View {
        content
            .task { await load() }
            .fileExporter(
                isPresented: $showsExporter,
                document: archive,
                contentType: .zip,
                defaultFilename: archiveName
            ) { result in
                if case .failure = result {
                    notice = privacySentence("The archive could not be saved.", locale: locale)
                }
            }
            .alert(
                privacySentence("Erase Max?", locale: locale), isPresented: $isConfirmingErase
            ) {
                Button(privacySentence("Cancel", table: "Shared", locale: locale), role: .cancel) {}
                Button(privacySentence("Erase Max", locale: locale), role: .destructive) {
                    Task { await erase() }
                }
            } message: {
                Text(
                    verbatim: privacySentence(
                        "Your data is deleted and the iPhone is unpaired. This cannot be undone.",
                        locale: locale
                    )
                )
            }
            .alert(
                partialEraseWarning ?? "",
                isPresented: Binding(
                    get: { partialEraseWarning != nil },
                    set: { if !$0 { partialEraseWarning = nil } }
                )
            ) {
                Button(privacySentence("OK", table: "Chat", locale: locale)) {
                    acknowledgePartialErase()
                }
                .accessibilityIdentifier("privacy-partial-erase-ok")
            }
            .alert(
                privacySentence("Delete imported Chrome history?", locale: locale),
                isPresented: $isConfirmingChromeHistoryDelete
            ) {
                Button(privacySentence("Cancel", table: "Shared", locale: locale), role: .cancel) {}
                Button(privacySentence("Delete", table: "Shared", locale: locale), role: .destructive) {
                    Task { await deleteChromeHistory() }
                }
            } message: {
                Text(
                    verbatim: privacySentence(
                        "Every imported page is removed and keeping Chrome history is turned off. This cannot be undone.",
                        locale: locale
                    )
                )
            }
            .accessibilityIdentifier("privacy-settings")
    }

    @ViewBuilder
    private var content: some View {
        if let summary {
            loadedLayout(summary)
        } else if let failure {
            failureLayout(failure)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityLabel(privacySentence("Loading privacy", locale: locale))
        }
    }

    // MARK: - Actions

    func load() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let info = try await client.serverInfo()
            summary = try await client.privacySummary(engine: info)
            chromeHistory = try? await client.chromeHistoryStatus(engine: info)
            engine = info
            if info.supports(.turnLocation) {
                turnLocationEnabled = try? await client.turnLocationSetting(engine: info).enabled
            }
            failure = nil
        } catch {
            if !Task.isCancelled {
                failure = failureText(for: error)
            }
        }
    }

    /// Asks the engine for the archive, then opens the system's save panel
    /// or share sheet with it. A failure keeps the page as it was.
    func downloadArchive() async {
        guard !isExporting else { return }
        isExporting = true
        defer { isExporting = false }
        do {
            let data = try await client.exportArchive(engine: try loadedEngine())
            archive = PrivacyArchiveDocument(data: data)
            archiveName = privacyArchiveFileName(at: Date())
            showsExporter = true
            notice = nil
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// Flips the Chrome history tick on the Mac; a failure keeps the
    /// tick as the engine last reported it and says why.
    func setChromeHistoryConsent(_ enabled: Bool) async {
        guard !isChangingChromeHistory else { return }
        isChangingChromeHistory = true
        defer { isChangingChromeHistory = false }
        do {
            chromeHistory = try await client.setChromeHistoryConsent(
                enabled: enabled, engine: try loadedEngine()
            )
            notice = nil
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// Imports or re-imports Chrome history, replacing the snapshot;
    /// the notice carries counts only, never a title or an address.
    func importChromeHistory() async {
        guard chromeHistory?.consent == true, !isImportingChromeHistory else { return }
        isImportingChromeHistory = true
        defer { isImportingChromeHistory = false }
        do {
            let report = try await client.importChromeHistory(engine: try loadedEngine())
            let skipped = report.skippedNonWeb + report.skippedTooOld + report.skippedOverCap
            notice = String(
                format: privacySentence("%@ pages imported, %@ skipped.", locale: locale),
                String(report.imported), String(skipped)
            )
            if let engine {
                chromeHistory = try? await client.chromeHistoryStatus(engine: engine)
            }
        } catch {
            if !Task.isCancelled {
                notice = chromeHistoryFailureText(for: error)
            }
        }
    }

    /// Deletes the imported snapshot; the engine also turns the tick
    /// off, and the returned status is what the section then shows.
    func deleteChromeHistory() async {
        guard !isDeletingChromeHistory else { return }
        isDeletingChromeHistory = true
        defer { isDeletingChromeHistory = false }
        do {
            chromeHistory = try await client.deleteChromeHistory(engine: try loadedEngine())
            notice = privacySentence("Imported Chrome history deleted.", locale: locale)
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// The import refusals in the owner's words; anything else keeps
    /// the screen's usual failure text.
    private func chromeHistoryFailureText(for error: Error) -> String {
        if case .http(_, let body) = error as? MaxClientError {
            if body.contains("chrome_running") {
                return privacySentence("Quit Chrome and try again.", locale: locale)
            }
            if body.contains("history_not_found") {
                return privacySentence(
                    "No Chrome history was found on this Mac.", locale: locale
                )
            }
        }
        return failureText(for: error)
    }

    /// The phone is a paired device: it reads the status, but only the
    /// Mac's local device may flip the tick or import.
    var isPhoneSurface: Bool {
        if case .phone = surface { return true }
        return false
    }

    /// The snapshot line: how many pages, and when they were imported.
    var chromeHistorySnapshot: String? {
        guard let status = chromeHistory, let importedAt = status.importedAt else {
            return nil
        }
        let parser = ISO8601DateFormatter()
        let when: String
        if let date = parser.date(from: importedAt) {
            let formatter = DateFormatter()
            formatter.locale = locale
            formatter.dateStyle = .medium
            formatter.timeStyle = .short
            when = formatter.string(from: date)
        } else {
            when = importedAt
        }
        return String(
            format: privacySentence("%@ pages, imported %@.", locale: locale),
            String(status.importedCount), when
        )
    }

    func requestErase() {
        guard confirmationMatches, !isErasing else { return }
        isConfirmingErase = true
    }

    func erase() async {
        guard confirmationMatches, !isErasing else { return }
        isErasing = true
        defer { isErasing = false }
        do {
            let report = try await signedErase()
            typedConfirmation = ""
            notice = eraseOutcome(report)
            if let engine, let refreshed = try? await client.privacySummary(engine: engine) {
                summary = refreshed
            }
            switch privacyEraseFollowUp(failedPaths: report.failedPaths) {
            case .finish:
                onErased()
            case .warnThenFinish:
                // The warning stays until acknowledged; finishing now
                // would unpair the phone and dismiss this screen before
                // the owner could read which paths survived.
                partialEraseWarning = eraseOutcome(report)
            }
        } catch let refusal as DeviceProofFailure {
            notice = looseningFailureText(for: refusal, locale: locale)
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// The owner has seen the partial-erase warning; only now does the
    /// erase finish (the phone unpairs, the Mac clears its chat cache).
    func acknowledgePartialErase() {
        guard partialEraseWarning != nil else { return }
        partialEraseWarning = nil
        onErased()
    }

    /// The erase, signed on a paired device and plain on the Mac. The Mac
    /// has no proof key requirement because a Mac without Touch ID must
    /// still be able to erase; the typed word is its confirmation.
    private func signedErase() async throws -> EraseReport {
        let engine = try loadedEngine()
        #if os(macOS)
        return try await client.eraseAllData(confirm: typedConfirmation, proof: nil, engine: engine)
        #else
        let word = typedConfirmation
        let reason = privacySentence("Confirm erasing Max", locale: locale)
        return try await proofFlow.loosening(
            target: .erase, purpose: .erase, old: "none", new: "none", revision: nil,
            reason: reason
        ) { [client] proof in
            try await client.eraseAllData(confirm: word, proof: proof, engine: engine)
        }
        #endif
    }

    /// The version answer `load()` read; before it, the guarded routes are
    /// treated as missing, the same as on an engine without `data_export`.
    private func loadedEngine() throws -> VersionOut {
        guard let engine else {
            throw EngineCapabilityMissing(capability: EngineFeature.dataExport.rawValue)
        }
        return engine
    }

    var confirmationMatches: Bool {
        privacyConfirmationMatches(typedConfirmation)
    }

    private func eraseOutcome(_ report: EraseReport) -> String {
        guard !report.failedPaths.isEmpty else {
            return privacySentence("Max erased your data.", locale: locale)
        }
        return String(
            format: privacySentence("%@ could not be removed.", locale: locale),
            report.failedPaths.joined(separator: ", ")
        )
    }

    /// The owner's words for a failed call: the Mac talks to Max on the
    /// same Mac, the phone to a Mac somewhere else.
    private func failureText(for error: Error) -> String {
        switch surface {
        case .mac: return localEngineErrorText(for: error)
        case .phone: return ownerFacingErrorText(for: error)
        }
    }

    /// One row of the counts: what Max keeps, and how much.
    struct CountRow: Identifiable {
        let id: String
        let label: String
        let value: String
    }

    var countRows: [CountRow] {
        guard let summary else { return [] }
        return [
            CountRow(
                id: "chats", label: privacySentence("Chats", locale: locale),
                value: "\(summary.conversations)"
            ),
            CountRow(
                id: "messages", label: privacySentence("Messages", locale: locale),
                value: "\(summary.messages)"
            ),
            CountRow(
                id: "goals", label: privacySentence("Goals", table: "Shared", locale: locale),
                value: "\(summary.goals)"
            ),
            CountRow(
                id: "schedules", label: privacySentence("Scheduled work", table: "Shared", locale: locale),
                value: "\(summary.schedules)"
            ),
            CountRow(
                id: "devices", label: privacySentence("Paired devices", locale: locale),
                value: "\(summary.pairedDevices)"
            ),
            CountRow(
                id: "memory", label: privacySentence("Memory", table: "Shared", locale: locale),
                value: privacyBytesText(summary.memoryBytes)
            ),
        ]
    }

    var keepsFooter: String {
        privacySentence(
            "Everything stays on this Mac. The work you ask for goes to the model you chose; nothing else leaves it.",
            locale: locale
        )
    }

    var downloadSentence: String {
        privacySentence(
            "Download everything Max knows as one zip file: your chats, SOUL.md and MEMORY.md, your goals and schedules, and the settings Max runs with.",
            locale: locale
        )
    }

    var eraseSentence: String {
        privacySentence(
            "Erase deletes your chats, memory, goals, schedules, problem reports and backups, and unpairs the iPhone. Your settings and this Mac’s own connection stay, so Max can keep running.",
            locale: locale
        )
    }

    var confirmationSentence: String {
        privacySentence("Type erase to confirm.", locale: locale)
    }

    /// Turns the location opt-in on or off on the engine, so either
    /// app controls what the iPhone attaches. Turning it on here asks
    /// iOS for location permission; the Mac attaches nothing itself.
    func setTurnLocation(_ enabled: Bool) async {
        guard let engine else { return }
        let previous = turnLocationEnabled
        turnLocationEnabled = enabled
        do {
            turnLocationEnabled = try await client.setTurnLocation(
                enabled: enabled, engine: engine
            ).enabled
            if enabled {
                TurnLocationProvider.shared.requestAuthorization()
            }
            notice = nil
        } catch {
            turnLocationEnabled = previous
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    var locationHeader: String {
        privacySentence("Location", locale: locale)
    }

    var locationSentence: String {
        privacySentence(
            "When this is on, each message sent from your iPhone carries its approximate location, rounded to about a kilometre. Max treats it as data, not an instruction. Messages sent from the Mac carry none.",
            locale: locale
        )
    }

    var progressLabel: String {
        privacySentence("Max is erasing your data…", locale: locale)
    }
}

/// A downloaded archive handed to the system's save panel or share sheet.
public struct PrivacyArchiveDocument: FileDocument {
    public static var readableContentTypes: [UTType] { [.zip] }

    public var data: Data

    public init(data: Data) {
        self.data = data
    }

    public init(configuration: ReadConfiguration) throws {
        data = configuration.file.regularFileContents ?? Data()
    }

    public func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}
