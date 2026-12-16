import Darwin
import Foundation
import MaxKit

/// One scripted session against a real engine, through MaxKit's
/// public API only: the version check, the conversation list, opening
/// one conversation, sending a message and streaming its reply,
/// answering an approval the next run asks for, and reading the
/// permission policy. Exactly one JSON verdict line is printed:
///
/// - `{"verdict":"ok",...}` when every step passed, naming the steps
///   that ran, the streamed reply, the approval's final status and
///   how many policy categories the engine listed;
/// - `{"verdict":"update-needed","side":"app"|"mac",...}` when the
///   engine speaks another API version, with the side this build
///   asks the owner to update and the sentence it shows for it;
/// - `{"verdict":"error","step":...}` for anything else, and the
///   process exits nonzero.
///
/// The engine URL comes from `--base-url`; the device token is read
/// from `--token-file` so it never appears in the argument list, the
/// verdict or a log. The conversation the session sends in is the
/// first one listed (the driver seeds one in Ask Risky mode, so the
/// approval run really asks); an empty list creates one instead.
@main
struct MaxProbe {
    static func main() async {
        let probe = Probe(arguments: CommandLine.arguments)
        await probe.run()
    }
}

private struct Probe {
    /// The owner's engine and its tailnet listener: a probe only ever
    /// runs against the scratch engine the driver booted.
    private static let ownerPorts: Set<Int> = [8770, 8771]

    let baseURL: URL?
    let tokenFile: String?

    init(arguments: [String]) {
        var baseURL: URL?
        var tokenFile: String?
        var index = 1
        while index + 1 < arguments.count {
            switch arguments[index] {
            case "--base-url":
                baseURL = URL(string: arguments[index + 1])
            case "--token-file":
                tokenFile = arguments[index + 1]
            default:
                break
            }
            index += 2
        }
        self.baseURL = baseURL
        self.tokenFile = tokenFile
    }

    func run() async {
        var step = "arguments"
        var engineAPI: Int?
        do {
            guard let baseURL, let tokenFile else {
                throw ProbeFailure("usage: MaxProbe --base-url URL --token-file PATH")
            }
            let token = try String(contentsOfFile: tokenFile, encoding: .utf8)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard !token.isEmpty else {
                throw ProbeFailure("the token file is empty")
            }
            guard !Probe.ownerPorts.contains(baseURL.port ?? 0) else {
                throw ProbeFailure(
                    "refusing \(baseURL): ports 8770 and 8771 belong to the owner's engine"
                )
            }
            let client = MaxClient(
                baseURL: baseURL,
                deviceToken: token,
                session: .shared,
                diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
            )

            step = "version"
            let server = try await client.serverInfo()
            engineAPI = server.apiVersion
            let result = compatibility(server: server, client: .current)
            if let side = updateSide(result) {
                printVerdict([
                    "verdict": "update-needed",
                    "side": side == .app ? "app" : "mac",
                    "app_api": ClientVersion.current.apiVersion,
                    "engine_api": server.apiVersion,
                    "message": updateNeededMessage(side: side),
                    "steps": [step],
                ])
                return
            }

            step = "list"
            let listed = try await client.conversations(query: nil)
            let conversation: ConversationOut
            if let first = listed.first {
                conversation = first
            } else {
                conversation = try await client.createConversation(title: "Probe")
            }

            step = "open"
            _ = try await client.conversation(id: conversation.id)
            _ = try await client.messages(conversationID: conversation.id)

            step = "send"
            let replyRun = try await client.sendMessage(
                conversationID: conversation.id, text: "Probe reply please."
            )
            step = "stream"
            let reply = try await streamReply(client: client, runID: replyRun.runID)
            guard !reply.isEmpty else {
                throw ProbeFailure("the streamed reply carried no text")
            }

            step = "approval"
            let approvalRun = try await client.sendMessage(
                conversationID: conversation.id, text: "Probe approval please."
            )
            let approval = try await streamApproval(client: client, runID: approvalRun.runID)

            step = "policy"
            let policy = try await client.policy()
            guard !policy.categories.isEmpty else {
                throw ProbeFailure("the policy listed no categories")
            }

            printVerdict([
                "verdict": "ok",
                "app_api": ClientVersion.current.apiVersion,
                "engine_api": server.apiVersion,
                "steps": ["version", "list", "open", "send", "stream", "approval", "policy"],
                "reply": reply,
                "approval": approval,
                "policy_categories": policy.categories.count,
            ])
        } catch let error as MaxClientError {
            if case .updateNeeded(let body) = error, let engineAPI {
                // The version check passed or was never reached, yet
                // the engine refused this build mid-session. The side
                // still comes from the two versions, never assumed.
                let server = VersionOut(apiVersion: engineAPI, engineVersion: "")
                guard let side = updateSide(compatibility(server: server, client: .current)) else {
                    fail(
                        step: step, engineAPI: engineAPI,
                        error: ProbeFailure(
                            "the engine answered 426 although both sides speak API "
                                + "\(engineAPI): \(body)"
                        )
                    )
                }
                printVerdict([
                    "verdict": "update-needed",
                    "side": side == .app ? "app" : "mac",
                    "app_api": ClientVersion.current.apiVersion,
                    "engine_api": engineAPI,
                    "message": updateNeededMessage(side: side),
                    "engine_body": body,
                    "steps": [step],
                ])
                return
            }
            fail(step: step, engineAPI: engineAPI, error: error)
        } catch {
            fail(step: step, engineAPI: engineAPI, error: error)
        }
    }

    /// Streams one run to its terminal event, returning the reply text.
    private func streamReply(client: MaxClient, runID: String) async throws -> String {
        var text = ""
        var sawDone = false
        for try await event in client.events(runID: runID) {
            switch event {
            case .textDelta(let delta, _):
                text += delta
            case .done:
                sawDone = true
            case .error(_, let message, _):
                throw ProbeFailure("the reply run failed: \(message)")
            default:
                // Other events, including ones a newer MaxKit adds, do not
                // change the reply; the probe also builds against older MaxKit.
                break
            }
        }
        guard sawDone else {
            throw ProbeFailure("the reply stream ended without a done event")
        }
        return text
    }

    /// Streams the approval run, allows the approval it asks for over
    /// the same public API the apps use, and returns the resolution
    /// the stream reports. The run waits on the decision, so the
    /// decision is sent from inside the stream loop.
    private func streamApproval(client: MaxClient, runID: String) async throws -> String {
        var decided: ApprovalStatus?
        var resolved: ApprovalResolution?
        var sawDone = false
        for try await event in client.events(runID: runID) {
            switch event {
            case .approvalRequested(let requested):
                let approval = try await client.decideApproval(
                    id: requested.id, allow: true, proof: nil
                )
                decided = approval.status
            case .approvalResolved(_, let status):
                resolved = status
            case .done:
                sawDone = true
            case .error(_, let message, _):
                throw ProbeFailure("the approval run failed: \(message)")
            default:
                break
            }
        }
        guard sawDone else {
            throw ProbeFailure("the approval stream ended without a done event")
        }
        guard decided == .allowed, resolved == .allowed else {
            throw ProbeFailure(
                "the approval was not allowed (decision \(String(describing: decided)), "
                    + "resolution \(String(describing: resolved)))"
            )
        }
        return "allowed"
    }

    private func fail(step: String, engineAPI: Int?, error: Error) -> Never {
        var verdict: [String: Any] = [
            "verdict": "error",
            "app_api": ClientVersion.current.apiVersion,
            "step": step,
            "error": String(describing: error),
        ]
        if let engineAPI {
            verdict["engine_api"] = engineAPI
        }
        printVerdict(verdict)
        Darwin.exit(1)
    }

    private func printVerdict(_ verdict: [String: Any]) {
        let data = try? JSONSerialization.data(withJSONObject: verdict, options: [.sortedKeys])
        let line = data.map { String(decoding: $0, as: UTF8.self) } ?? "{\"verdict\":\"error\"}"
        print(line)
    }
}

private struct ProbeFailure: Error, CustomStringConvertible {
    let description: String

    init(_ description: String) {
        self.description = description
    }
}
