import Foundation
import MaxKit
import Observation

/// The onboarding window's state: the grants maxd reports and the dictation model.
///
/// The steps are pure (`onboardingSteps`); this type only reads them from maxd and
/// installs the model, so the window never invents a row.
@MainActor
@Observable
final class OnboardingSession {
    private(set) var permissions: Permissions?
    private(set) var errorText: String?
    private(set) var isLoading = false
    private(set) var modelState = DictationModelState.unknown

    private var client: MaxClient?

    /// The rows the window shows: none until maxd has answered.
    var steps: [OnboardingStep] {
        guard let permissions else { return [] }
        return onboardingSteps(
            permissions: permissions, dictationModelInstalled: modelState == .installed
        )
    }

    /// True only when every step is done, so "Done" stays off until the last grant.
    var isComplete: Bool {
        permissions != nil && onboardingIsComplete(steps)
    }

    /// Reads the grants from maxd, then the model's state on this Mac.
    func refresh() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            if client == nil { client = try makeClient() }
            guard let client else { return }
            permissions = try await client.permissions()
            errorText = nil
            await readModelState()
        } catch {
            permissions = nil
            client = nil
            errorText = error.localizedDescription
        }
    }

    /// Downloads the stored language's model. Progress and failure stay on the row.
    func installDictationModel() async {
        guard modelState != .downloading else { return }
        modelState = .downloading
        do {
            let locale = try dictationLocale(
                from: storedDictationLocaleIdentifier(defaults: .standard)
            )
            try await DictationModel.install(locale: locale)
            modelState = .installed
        } catch {
            modelState = .failed(error.localizedDescription)
        }
    }

    private func readModelState() async {
        guard modelState != .downloading else { return }
        do {
            let locale = try dictationLocale(
                from: storedDictationLocaleIdentifier(defaults: .standard)
            )
            let installed = await DictationModel.isInstalled(locale: locale)
            modelState = installed ? .installed : .missing
        } catch {
            modelState = .failed(error.localizedDescription)
        }
    }

    /// The client over loopback with the token maxd wrote for this app.
    private func makeClient() throws -> MaxClient {
        guard let baseURL = MacConnection.engineURL else {
            preconditionFailure("the engine URL literal is invalid")
        }
        let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
        return MaxClient(baseURL: baseURL, deviceToken: token, session: .shared, diagnostics: .shared)
    }
}
