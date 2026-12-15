import Foundation
import XCTest
@testable import MaxKit

final class EngineCopyTests: XCTestCase {
    private let tr = Locale(identifier: "tr")
    private let en = Locale(identifier: "en_US")

    func testEngineTitlesAreLocalizedWithoutRewritingOwnerTitles() throws {
        for (kind, stored, turkish) in [
            ("ideas", "Generate ideas", "Fikir üret"),
            ("memory_tidy", "Tidy up memory", "Hafızayı düzenle"),
        ] {
            var item = try conversation(kind: kind, title: stored)
            item.previewKind = kind == "ideas" ? .ideasPrompt : .memoryTidyPrompt
            XCTAssertEqual(drawerSideChat(from: item, locale: tr).title, turkish)
            XCTAssertEqual(drawerSideChat(from: item, locale: en).title, stored)
            XCTAssertNil(drawerSideChat(from: item, locale: tr).preview)
        }

        let owner = try conversation(kind: "literal", title: "Generate ideas")
        XCTAssertEqual(drawerSideChat(from: owner, locale: tr).title, "Generate ideas")
        XCTAssertEqual(drawerSideChat(from: owner, locale: tr).preview, "Generate ideas")
    }

    func testAMissingTitleKindFailsToDecodeClearly() {
        let wire = #"{"id":"c","title":"Generate ideas","origin":"chat","created_at":"2026-12-10T00:00:00Z"}"#
        XCTAssertThrowsError(try JSONDecoder().decode(ConversationOut.self, from: Data(wire.utf8))) {
            XCTAssertEqual($0 as? ConversationTitleError, .missingKind)
            XCTAssertNotNil((($0 as? ConversationTitleError)?.errorDescription))
        }
    }

    func testAnUnknownTitleKindDecodesAsUnknown() throws {
        let wire = #"{"id":"c","title":"Generate ideas","origin":"chat","created_at":"2026-12-10T00:00:00Z","title_kind":"future"}"#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(wire.utf8))
        XCTAssertEqual(conversation.titleKind, .unknown("future"))
    }

    func testAllKnownErrorCodesUseAuthoredEnglishAndTurkish() {
        let cases: [(RunErrorCode, String, String)] = [
            (.auth, "Connect your model provider and try again.", "Model sağlayıcını bağlayıp tekrar dene."),
            (.entitlement, "Your provider account cannot use this model.", "Sağlayıcı hesabın bu modeli kullanamıyor."),
            (.quota, "Your model provider’s usage limit was reached.", "Model sağlayıcının kullanım sınırına ulaşıldı."),
            (.reset, "Your model provider reset the run. Try again.", "Model sağlayıcın işi sıfırladı. Tekrar dene."),
            (.transient, "The model provider could not finish. Try again.", "Model sağlayıcın işi bitiremedi. Tekrar dene."),
            (.malformed, "The model provider returned a reply Max could not use.", "Model sağlayıcının yanıtını Max kullanamadı."),
            (.unavailable, "Max could not start this run.", "Max bu işi başlatamadı."),
            (.interrupted, "Max stopped before this reply finished.", "Max bu yanıtı bitiremeden durdu."),
            (.timedOut, "Timed out: this took too long.", "Zaman aşımı: bu iş çok uzun sürdü."),
            (.tooLate, "Skipped: this scheduled run was more than 7 days late.", "Atlandı: bu zamanlanmış çalışma 7 günden fazla gecikmişti."),
            (.ownerHoldExpired, "You held control for an hour, so Max ended this run. Resume to continue.", "Kontrolü bir saat sende tuttun, Max bu çalışmayı bitirdi. Devam etmek için sürdür."),
            (
                .noProgress, "Stopped: Max kept repeating the same step without getting further.",
                "Durduruldu: Max ilerlemeden aynı adımı tekrarlayıp durdu."
            ),
        ]
        for (code, english, turkish) in cases {
            XCTAssertFalse(code.isUnknown)
            let failure = MessageFailureOut(code: code, message: "wire diagnostic", errorDetail: nil)
            XCTAssertEqual(runErrorText(for: failure, locale: en), english)
            XCTAssertEqual(runErrorText(for: failure, locale: tr), turkish)
        }
    }

    func testQuotaErrorNamesTheResetTime() {
        let resetsAt = Int(Date().timeIntervalSince1970) + 3 * 3600
        let failure = MessageFailureOut(
            code: .quota, message: "wire diagnostic",
            errorDetail: RunErrorDetail(kind: "quota", resetsAt: resetsAt)
        )
        let now = Date()
        XCTAssertEqual(
            runErrorText(for: failure, locale: en),
            quotaResetText(resetsAt: resetsAt, now: now, locale: en)
        )
        XCTAssertEqual(
            runErrorText(for: failure, locale: tr),
            quotaResetText(resetsAt: resetsAt, now: now, locale: tr)
        )
    }

    func testQuotaResetTextWordsTheRelativeTime() {
        let now = Date(timeIntervalSince1970: 1_796_900_000)
        XCTAssertEqual(
            quotaResetText(resetsAt: 1_796_900_000 + 3 * 3600, now: now, locale: en),
            "Your model provider’s usage limit was reached. It resets in 3 hours."
        )
        XCTAssertEqual(
            quotaResetText(resetsAt: 1_796_900_000 + 3 * 3600, now: now, locale: tr),
            "Model sağlayıcının kullanım sınırına ulaşıldı. 3 saat sonra sıfırlanır."
        )
        XCTAssertEqual(
            quotaResetText(resetsAt: 1_796_900_000 - 60, now: now, locale: en),
            "Your model provider’s usage limit was reached."
        )
    }

    func testQuotaErrorEventCarriesTheResetTime() throws {
        let wire = #"{"type":"error","code":"quota","message":"the limit is used up","resets_at":1796910800}"#
        let event = try JSONDecoder().decode(RunEvent.self, from: Data(wire.utf8))
        XCTAssertEqual(
            event,
            .error(
                code: .quota, message: "the limit is used up",
                detail: RunErrorDetail(kind: "quota", resetsAt: 1796910800)
            )
        )
        // The same reset time inside error_detail reads the same.
        let detailed = #"{"type":"error","code":"quota","message":"the limit is used up","error_detail":{"kind":"quota","resets_at":1796910800}}"#
        XCTAssertEqual(
            try JSONDecoder().decode(RunEvent.self, from: Data(detailed.utf8)),
            event
        )
    }

    func testTimedOutWordingFollowsTheRunKind() {
        let cases: [(String, String, String)] = [
            ("timed_out_chat", "Timed out: the reply took too long.", "Zaman aşımı: yanıt çok uzun sürdü."),
            (
                "timed_out_scheduled", "Timed out: the scheduled run took too long.",
                "Zaman aşımı: zamanlanmış iş çok uzun sürdü."
            ),
            (
                "timed_out_tidy", "Timed out: the memory tidy run took too long.",
                "Zaman aşımı: hafıza düzenleme işi çok uzun sürdü."
            ),
            ("timed_out_text_job", "Timed out: the job took too long.", "Zaman aşımı: iş çok uzun sürdü."),
            (
                "timed_out_silent", "Stopped: no output and no tool activity for 10 minutes.",
                "Durduruldu: 10 dakikadır çıktı ya da araç etkinliği yok."
            ),
        ]
        for (kind, english, turkish) in cases {
            let detail = RunErrorDetail(kind: kind, requiredProvider: nil, configuredProvider: nil)
            let failure = MessageFailureOut(code: .timedOut, message: "wire diagnostic", errorDetail: detail)
            XCTAssertEqual(runErrorText(for: failure, locale: en), english)
            XCTAssertEqual(runErrorText(for: failure, locale: tr), turkish)
        }
    }

    func testOldTitleKindAndNewHintLocalizeAnIdeasActivityRow() throws {
        let item = try activity(code: "interrupted", detailKind: "owner_stopped")
        XCTAssertEqual(item.titleKind, .prompt) // The legacy engine field remains readable by older apps.
        XCTAssertEqual(activityTitleText(for: item, locale: tr), "Fikir üret")
        XCTAssertEqual(activityTitleText(for: item, locale: en), "Generate ideas")
        XCTAssertEqual(activityDetailText(for: item, locale: tr), "Sen durdurdun.")
        XCTAssertEqual(activityDetailText(for: item, locale: en), "Stopped by the owner.")
    }

    func testScheduleProviderMismatchRendersTheConfiguredAndRequiredProvider() throws {
        let json = #"""
            {"id":"r","schedule_id":"s","conversation_id":"c","title":"Morning",
             "title_kind":"prompt","summary":"legacy text","finished_at":"2026-12-10T00:00:00Z",
             "status":"failed","error_code":"unavailable","error_detail":{"kind":"schedule_provider_mismatch",
             "required_provider":"claude-subscription","configured_provider":"scripted"}}
            """#
        let row = try JSONDecoder().decode(FeedItem.self, from: Data(json.utf8))
        XCTAssertEqual(
            feedSummaryText(for: row, locale: en),
            "Schedule requires claude-subscription; Max is configured for scripted."
        )
        XCTAssertEqual(
            feedSummaryText(for: row, locale: tr),
            "Zamanlanmış iş claude-subscription gerektiriyor; Max şu anda scripted kullanıyor."
        )
    }

    func testLiveStoppedLineAndUnknownCodeUseTheSharedFormatter() throws {
        let stopped = #"{"type":"error","code":"interrupted","message":"old error","error_detail":{"kind":"owner_stopped"}}"#
        let future = #"{"type":"error","code":"new_engine_failure","message":"Message from the newer engine."}"#
        let transcript = ChatTranscript.idle(messages: [])
        let stop = try JSONDecoder().decode(RunEvent.self, from: Data(stopped.utf8))
        let error = try JSONDecoder().decode(RunEvent.self, from: Data(future.utf8))
        let now = Date(timeIntervalSince1970: 0)

        XCTAssertEqual(applying(stop, at: now, to: transcript, locale: tr).failure, "Sen durdurdun.")
        XCTAssertEqual(applying(stop, at: now, to: transcript, locale: en).failure, "Stopped by the owner.")
        XCTAssertEqual(applying(error, at: now, to: transcript, locale: tr).failure, "Message from the newer engine.")
        let row = try activity(code: "new_engine_failure", detailKind: "owner_stopped")
        XCTAssertEqual(activityDetailText(for: row, locale: tr), "legacy text")
    }

    func testNoProgressShowsOneLocalizedLineNotTheEngineReason() throws {
        // Task 339 round-2 review: the engine's no_progress reason names
        // the repeated tools in English; the chat line and the Activity
        // row show the localized line instead, in both locales.
        let reason = "Stopped: browser_act and browser_look alternate, after a warning."
        let event = try JSONDecoder().decode(
            RunEvent.self,
            from: Data(#"{"type":"error","code":"no_progress","message":"\#(reason)"}"#.utf8)
        )
        let transcript = ChatTranscript.idle(messages: [])
        let now = Date(timeIntervalSince1970: 0)
        XCTAssertEqual(
            applying(event, at: now, to: transcript, locale: en).failure,
            "Stopped: Max kept repeating the same step without getting further."
        )
        XCTAssertEqual(
            applying(event, at: now, to: transcript, locale: tr).failure,
            "Durduruldu: Max ilerlemeden aynı adımı tekrarlayıp durdu."
        )
        let wire = """
            {"id":"r","conversation_id":"c","kind":"failed","title":"Read the page",
             "icon":"alert","title_kind":"prompt","state":"failed","detail":"\(reason)",
             "time":"2026-12-10T00:00:00Z","error_code":"no_progress"}
            """
        let row = try JSONDecoder().decode(ActivityItem.self, from: Data(wire.utf8))
        XCTAssertEqual(row.detail, reason)
        XCTAssertEqual(
            activityDetailText(for: row, locale: en),
            "Stopped: Max kept repeating the same step without getting further."
        )
        XCTAssertEqual(
            activityDetailText(for: row, locale: tr),
            "Durduruldu: Max ilerlemeden aynı adımı tekrarlayıp durdu."
        )
    }

    func testCachedHistoryReformatsTheFailureInTheNewLocale() throws {
        let wire = #"""
            {"id":"0123456789abcdef0123456789abcdef","conversation_id":"c","role":"user","text":"Hi",
             "created_at":"2026-12-10T00:00:00Z","failure":{"code":"interrupted","message":"legacy text",
             "error_detail":{"kind":"owner_stopped"}}}
            """#
        let source = try JSONDecoder().decode(MessageOut.self, from: Data(wire.utf8))
        let turkish = try chatMessage(from: source, locale: tr)
        XCTAssertEqual(turkish.failure, "Sen durdurdun.")
        let cached = messageOut(from: turkish, conversationID: "c")
        XCTAssertEqual(cached.failure, source.failure)
        XCTAssertEqual(try chatMessage(from: cached, locale: en).failure, "Stopped by the owner.")
    }

    private func conversation(kind: String, title: String) throws -> ConversationOut {
        let wire = """
            {"id":"c","title":"\(title)","preview":"\(title)","created_at":"2026-12-10T00:00:00Z",
             "origin":"chat","title_kind":"\(kind)"}
            """
        return try JSONDecoder().decode(ConversationOut.self, from: Data(wire.utf8))
    }

    private func activity(code: String, detailKind: String) throws -> ActivityItem {
        let wire = """
            {"id":"r","conversation_id":"c","kind":"interrupted","title":"Generate ideas",
             "icon":"alert","title_kind":"prompt","state":"interrupted","detail":"legacy text",
             "time":"2026-12-10T00:00:00Z","engine_title_kind":"ideas",
             "error_code":"\(code)","error_detail":{"kind":"\(detailKind)"}}
            """
        return try JSONDecoder().decode(ActivityItem.self, from: Data(wire.utf8))
    }
}
