import XCTest
@testable import MaxKit

/// Task 530: the optional-response-fields list the contract gate reads
/// from this checkout. The engine marks every response field it always
/// sends as required, so a field added to a response is breaking for
/// this app against the installed engine, which does not send it,
/// unless this app decodes it as optional (a capability flag on
/// `GET /v1/version`). The list names those fields, and every entry is
/// proven here by decoding one minimal row of the listed route's own
/// model with the field absent: the row must still be there, with the
/// property nil. A listed field with no row check fails, so the list
/// cannot excuse a field the build would refuse to decode.
final class OptionalResponseFieldsTests: XCTestCase {

    private struct Entry: Decodable {
        let field: String
        let type: String
    }

    func testEveryListedFieldDecodesAsOptionalInItsRow() throws {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: "optional-response-fields", withExtension: "json")
        )
        let entries = try JSONDecoder().decode([Entry].self, from: Data(contentsOf: url))
        for entry in entries {
            let check = try XCTUnwrap(
                rowCheck(entry.field),
                "optional-response-fields.json lists \(entry.field) with no row decode check"
            )
            XCTAssertTrue(
                try check(),
                "\(entry.field) (\(entry.type)) does not decode as optional in its row"
            )
        }
    }

    func testEscapeStopReadinessDecodesWhenReported() throws {
        let cases: [(String, EscapeStopReadiness)] = [
            ("ready", .ready),
            ("needs_input_monitoring", .needsInputMonitoring),
            ("unavailable", .unavailable),
            ("future_state", .unknown("future_state")),
        ]
        for (raw, expected) in cases {
            let payload: [String: Any] = [
                "accessibility": "granted", "screen_recording": "denied",
                "automation": [String](), "esc_stop": raw,
            ]
            let json = try JSONSerialization.data(withJSONObject: payload)
            let row = try JSONDecoder().decode(Permissions.self, from: json)
            XCTAssertEqual(row.escStop, expected)
        }
    }

    func testAListedFieldWithoutARowCheckFails() {
        XCTAssertNil(rowCheck("GET /v1/version response 200.a_field_from_the_future"))
    }

    /// The row check for a listed field, or nil when there is none. Each
    /// check decodes one row of the route's own model without the field
    /// and returns whether the row survived with the property nil. Add a
    /// case with each entry, for example:
    ///
    ///     case "GET /v1/version response 200.some_flag":
    ///         return {
    ///             let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
    ///             let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
    ///             return row.someFlag == nil
    ///         }
    ///
    /// A field this build never decodes (no property at all) is listed
    /// too: its check decodes the row without the key and compares it
    /// with the expected value, so a later non-optional property for the
    /// field throws here and fails the entry.
    private func rowCheck(_ field: String) -> (() throws -> Bool)? {
        switch field {
        case "GET /v1/settings/daily-ideas response 200.enabled":
            return {
                try JSONDecoder().decode(DailyIdeaNotificationSettings.self, from: Data("{}".utf8))
                    .enabled == nil
            }
        case "GET /v1/approvals response 200[].details[].kind",
            "POST /v1/approvals/{approval_id}/decision response 200.details[].kind",
            "GET /v1/runs/{run_id}/events response 200<approval_requested>.details[].kind":
            // All three routes decode `details[]` through ApprovalDetail.
            return {
                let json = #"{"label":"Command","value":"ls","sensitive":false}"#
                let row = try JSONDecoder().decode(ApprovalDetail.self, from: Data(json.utf8))
                return row.label == "Command" && row.value == "ls" && row.kind == nil
            }
        case "GET /v1/approvals response 200[].title_args.entry",
            "GET /v1/approvals response 200[].title_args.username",
            "POST /v1/approvals/{approval_id}/decision response 200.title_args.entry",
            "POST /v1/approvals/{approval_id}/decision response 200.title_args.username",
            "GET /v1/runs/{run_id}/events response 200<approval_requested>.title_args.entry",
            "GET /v1/runs/{run_id}/events response 200<approval_requested>.title_args.username":
            // All three routes decode `title_args` through ApprovalTitleArgs,
            // which has no entry or username property: the app never reads
            // them, so their absence cannot break the row.
            return {
                let json = #"{"site":"example.com","app":"","control":"","goal":"","file":""}"#
                let row = try JSONDecoder().decode(ApprovalTitleArgs.self, from: Data(json.utf8))
                return row == ApprovalTitleArgs(site: "example.com")
            }
        case "GET /v1/approvals response 200[].ask_reason",
            "POST /v1/approvals/{approval_id}/decision response 200.ask_reason",
            "GET /v1/approvals response 200[].always_allow_site",
            "POST /v1/approvals/{approval_id}/decision response 200.always_allow_site":
            // Approval decodes always_allow_site as nil from an engine
            // that predates the offer (task 246).
            return {
                let json = #"{"id":"a1","run_id":"r1","tool":"browser_navigate","category":"web_browsing","summary":"Open example.com","status":"pending","created_at":"2026-12-15T00:00:00+00:00","decided_at":null,"decided_by_device":null}"#
                let row = try JSONDecoder().decode(Approval.self, from: Data(json.utf8))
                return row.id == "a1" && row.alwaysAllowSite == nil && row.askReason == nil
            }
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.ask_reason",
            "GET /v1/runs/{run_id}/events response 200<approval_requested>.always_allow_site":
            // The approval_requested event decodes the offer as nil
            // when an older engine does not send it.
            return {
                let json = #"{"type":"approval_requested","approval_id":"a1","category":"web_browsing","summary":"Open example.com"}"#
                let row = try JSONDecoder().decode(RunEvent.self, from: Data(json.utf8))
                guard case .approvalRequested(let event) = row else { return false }
                return event.id == "a1" && event.alwaysAllowSite == nil && event.askReason == nil
            }
        case "GET /v1/conversations/{conversation_id}/messages response 200[].failure.can_resume":
            // MessageFailureOut decodes can_resume as false when absent.
            return {
                let json = #"{"code":"interrupted","message":"Stopped","error_detail":null}"#
                let row = try JSONDecoder().decode(MessageFailureOut.self, from: Data(json.utf8))
                return row == MessageFailureOut(code: .interrupted, message: "Stopped", errorDetail: nil)
            }
        case "GET /v1/activity response 200[].can_resume",
            "GET /v1/activity response 200[].refusal",
            "GET /v1/activity response 200[].outcome",
            "GET /v1/activity response 200[].narrative",
            "GET /v1/activity response 200[].subagents":
            // ActivityItem decodes can_resume as false and refusal, outcome
            // and narrative as nil when the installed engine does not send them;
            // it has no subagents property (task 547), so that key's absence
            // cannot break the row.
            return {
                let json =
                    #"[{"id":"activity-1","conversation_id":"conversation-1","kind":"chat","#
                    + #""title":"Title","title_kind":"prompt","detail":"Detail","icon":"chat","#
                    + #""time":"2026-12-12T10:00:00+00:00","state":"finished","#
                    + #""engine_title_kind":"literal","actions":["browsed_web"]}]"#
                let rows = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
                return rows.count == 1 && rows.first?.id == "activity-1"
                    && rows.first?.canResume == false && rows.first?.refusal == nil
                    && rows.first?.outcome == nil && rows.first?.narrative == nil
            }
        case "GET /v1/permissions response 200.full_disk_access",
            "GET /v1/permissions response 200.esc_stop":
            // Neither grant is present on engines that predate these fields.
            return {
                let json =
                    #"{"accessibility":"granted","screen_recording":"denied","automation":[],"#
                    + #""calendar":"not_asked","reminders":"not_asked"}"#
                let row = try JSONDecoder().decode(Permissions.self, from: Data(json.utf8))
                return row.accessibility == .granted && row.automation.isEmpty
                    && row.fullDiskAccess == nil && row.escStop == nil
            }
        case "GET /v1/permissions response 200.contacts":
            // Permissions decodes contacts as nil from an engine that
            // predates it, and shows no Contacts row then.
            return {
                let json =
                    #"{"accessibility":"granted","screen_recording":"denied","automation":[],"#
                    + #""calendar":"not_asked","reminders":"not_asked"}"#
                let row = try JSONDecoder().decode(Permissions.self, from: Data(json.utf8))
                return row.accessibility == .granted && row.automation.isEmpty
                    && row.contacts == nil
            }
        case "GET /v1/schedules response 200[].hook_enabled",
            "GET /v1/schedules/{schedule_id} response 200.hook_enabled",
            "PATCH /v1/schedules/{schedule_id} response 200.hook_enabled",
            "POST /v1/schedules response 201.hook_enabled",
            "PUT /v1/schedules/{schedule_id}/claude response 200.hook_enabled":
            // All five routes answer a ScheduleOut, which MaxKit decodes as
            // Schedule; it has no hook_enabled property, so the app never
            // reads it and its absence cannot break the row.
            return {
                let json =
                    #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15Z","#
                    + #""cron":"0 9 * * 1-5","enabled":true,"goal_id":null,"id":"schedule-1","#
                    + #""kind":"cron","last_slot":null,"needs_desktop":false,"prompt":"Check","#
                    + #""provider":"claude-subscription","run_at":null,"timezone":"UTC"}"#
                let row = try JSONDecoder().decode(Schedule.self, from: Data(json.utf8))
                return row.id == "schedule-1" && row.kind == .cron && row.enabled
            }
        case "GET /v1/conversations response 200[].pinned",
            "POST /v1/conversations response 201.pinned",
            "GET /v1/conversations/{conversation_id} response 200.pinned",
            "PATCH /v1/conversations/{conversation_id} response 200.pinned",
            "GET /v1/conversations response 200[].tainted",
            "POST /v1/conversations response 201.tainted",
            "GET /v1/conversations/{conversation_id} response 200.tainted",
            "PATCH /v1/conversations/{conversation_id} response 200.tainted":
            // All four routes answer a ConversationOut, which MaxKit decodes
            // without a tainted property (task 319): the app never reads it,
            // so its absence cannot break the row.
            return {
                let json =
                    #"{"id":"c1","title":null,"created_at":"2026-12-11T13:00:00Z","#
                    + #""display_title":"Chat","last_message_at":"2026-12-11T13:00:00Z","#
                    + #""preview":null,"approval_mode":"full_auto","origin":"chat","#
                    + #""title_kind":"literal"}"#
                let row = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
                return row.id == "c1" && row.origin == .chat && row.titleKind == .literal && row.pinned == nil
            }
        case "GET /v1/conversations/{conversation_id}/messages response 200[].items[]<cards>.cards[].original_price":
            // CardOut decodes original_price as optional (task 641), so a
            // card from an engine that predates it reads as having none.
            return {
                let json =
                    #"{"title":"Sony XM5","subtitle":"Sony","price":"$299","#
                    + #""url":"https://shop.example/1"}"#
                let row = try JSONDecoder().decode(CardOut.self, from: Data(json.utf8))
                return row.originalPrice == nil && row == CardOut(
                    title: "Sony XM5", subtitle: "Sony", price: "$299", url: "https://shop.example/1"
                )
            }
        case "GET /v1/library response 200[].message_id",
            "GET /v1/library response 200[].chat_title",
            "GET /v1/library response 200[].width",
            "GET /v1/library response 200[].height",
            "GET /v1/library response 200[].duration_seconds":
            // LibraryEntry decodes message_id as optional (task 914), so a
            // listing from an engine that predates it still opens the chat,
            // at its end.
            return {
                let json = #"{"id":"att-1","kind":"media","source":"you","name":"photo.png","#
                    + #""content_type":"image/png","size":1024,"#
                    + #""created_at":"2026-12-10T07:00:00+00:00","conversation_id":"chat-1"}"#
                let row = try JSONDecoder().decode(LibraryEntry.self, from: Data(json.utf8))
                return row.messageID == nil && row.chatTitle == nil && row.width == nil
                    && row.height == nil && row.durationSeconds == nil
                    && row.conversationID == "chat-1"
            }
        case "GET /v1/conversations/{conversation_id}/messages response 200[].items[]<office_file>.open_path":
            // MessageItemOut decodes open_path as optional (task 889), so a
            // card from an engine that predates it has no verified path and
            // its buttons stay disabled.
            return {
                let json = #"{"id":"c","type":"office_file","fallback":"f","name":"Book.xlsx","#
                    + #""format":"xlsx","action":"appended","summary":"2 sheets","#
                    + #""size_bytes":2048,"path":"~/Book.xlsx"}"#
                let row = try JSONDecoder().decode(MessageItemOut.self, from: Data(json.utf8))
                return row.openPath == nil && row.path == "~/Book.xlsx"
            }
        case "GET /v1/version response 200.message_source":
            // Task 698 reads message_source to gate the send's source
            // and the instant-commands switch; an engine without it
            // decodes with the flag nil, which reads as off.
            return {
                let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
                let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
                return row.messageSource == nil
            }
        case "GET /v1/version response 200.reply_to",
            "GET /v1/version response 200.message_source",
            "GET /v1/version response 200.always_allow_site":
            // VersionOut has no reply_to, message_source or always_allow_site
            // property (tasks 641, 691, 246): the app does not read the flags,
            // so an engine without them decodes as before.
            return {
                let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
                let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
                return row.apiVersion == 3 && row.engineVersion == "0.1.0" && row.chatQueue == true
            }
        case "GET /v1/version response 200.schedule_create_id":
            // VersionOut decodes schedule_create_id as optional (task 761): an
            // engine without it reads as nil, and the app sends no intent id.
            return {
                let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
                let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
                return row.apiVersion == 3 && row.scheduleCreateID == nil
            }
        case "GET /v1/schedules response 200[].created_by",
            "GET /v1/schedules/{schedule_id} response 200.created_by",
            "PATCH /v1/schedules/{schedule_id} response 200.created_by",
            "POST /v1/schedules response 201.created_by",
            "PUT /v1/schedules/{schedule_id}/claude response 200.created_by":
            // All five routes answer a ScheduleOut, which MaxKit decodes as
            // Schedule; created_by (task 326) decodes as nil from an engine
            // that predates it, and the row reads as the owner's.
            return {
                let json =
                    #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15Z","#
                    + #""cron":"0 9 * * 1-5","enabled":true,"goal_id":null,"id":"schedule-1","#
                    + #""kind":"cron","last_slot":null,"needs_desktop":false,"prompt":"Check","#
                    + #""provider":"claude-subscription","run_at":null,"timezone":"UTC"}"#
                let row = try JSONDecoder().decode(Schedule.self, from: Data(json.utf8))
                return row.id == "schedule-1" && row.createdBy == nil && !row.createdByMax
            }
        case "GET /v1/version response 200.identity_file":
            // Task 540: an engine before IDENTITY.md never sends the flag;
            // VersionOut reads it as nil and the apps never ask that engine
            // for the identity document.
            return {
                let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
                let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
                return row.apiVersion == 3 && row.identityFile == nil
            }
        case "GET /v1/version response 200.push_notifier_running":
            return {
                let json = #"{"api_version":3,"engine_version":"0.1.0","push_available":false}"#
                let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
                return row.pushNotifierRunning == nil && row.effectivePushAvailable == false
            }
        case "GET /v1/approvals response 200[].scope_offered",
            "POST /v1/approvals/{approval_id}/decision response 200.scope_offered":
            return {
                let json = #"{"id":"a1","run_id":"r1","tool":"desktop_look","category":"desktop_control","#
                    + #""categories":["desktop_control"],"summary":"Look","status":"pending","#
                    + #""created_at":"2026-12-15T00:00:00Z","decided_at":null,"decided_by_device":null}"#
                let row = try JSONDecoder().decode(Approval.self, from: Data(json.utf8))
                return row.id == "a1" && row.status == .pending
            }
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.scope_offered":
            return {
                let json = #"{"type":"approval_requested","approval_id":"a1","category":"desktop_control","summary":"Look"}"#
                let event = try JSONDecoder().decode(RunEvent.self, from: Data(json.utf8))
                let expected = ApprovalRequestedEvent(id: "a1", category: .desktopControl,
                    categories: [.desktopControl], summary: "Look")
                return event == .approvalRequested(expected)
            }
        case "GET /v1/version response 200.attachment_limits.video_max_bytes",
            "GET /v1/version response 200.attachment_limits.video_media_types":
            // An engine before video attachments (task 574) sends the
            // limits without the video pair; AttachmentLimitsOut reads
            // both as nil and that engine takes no video.
            return {
                let json =
                    #"{"max_per_message":10,"max_message_bytes":10,"max_message_pdf_pages":1,"#
                    + #""max_upload_bytes":10,"image_max_edge_px":10,"image_max_bytes":10,"#
                    + #""image_media_types":["image/png"],"pdf_max_bytes":10,"pdf_max_pages":1,"#
                    + #""text_max_bytes":10,"text_suffixes":[".txt"]}"#
                let row = try JSONDecoder().decode(AttachmentLimitsOut.self, from: Data(json.utf8))
                return row.maxPerMessage == 10 && row.videoMaxBytes == nil
                    && row.videoMediaTypes == nil
            }
        case "PUT /v1/attachments/{attachment_id} response 422.detail.code",
            "POST /v1/conversations/{conversation_id}/messages response 422.detail.code":
            // Both refusals decode through EngineRefusalEnvelope,
            // whose code is nil when an older engine sends only
            // its sentence (task 672).
            return {
                let json = #"{"detail":{}}"#
                let row = try JSONDecoder().decode(
                    EngineRefusalEnvelope.self, from: Data(json.utf8))
                return row.detail?.code == nil
                    && EngineRefusalEnvelope.code(
                        in: #"{"detail":"This attachment is not available."}"#) == nil
            }
        case "GET /v1/policy response 200.site_rules",
            "PATCH /v1/policy/categories/{category_id} response 200.site_rules",
            "DELETE /v1/policy/site-rules/{scheme}/{host} response 200.site_rules":
            // All three answer PermissionPolicy; site_rules decodes empty
            // from an engine that predates per-site rules (task 246).
            return {
                let json = #"{"revision":1,"categories":[]}"#
                let row = try JSONDecoder().decode(PermissionPolicy.self, from: Data(json.utf8))
                return row.revision == 1 && row.siteRules.isEmpty
            }
        case "GET /v1/memory-changes response 200.passes_last_24h":
            // MemoryChangesPage has no passes_last_24h property (task
            // 836): the counts are diagnostics the app does not read,
            // so an engine without them decodes as before.
            return {
                let json = #"{"changes":[],"next_before":null}"#
                let row = try JSONDecoder().decode(MemoryChangesPage.self, from: Data(json.utf8))
                return row == MemoryChangesPage(changes: [], nextBefore: nil)
            }
        default:
            return nil
        }
    }
}
