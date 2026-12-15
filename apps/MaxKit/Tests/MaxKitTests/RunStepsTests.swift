import XCTest
@testable import MaxKit

/// Task 539: the activity tab lists runs with their steps, not chats.
/// The wire mapping keeps groups in agent order and the step words
/// come from the catalog, never from raw tool ids.
final class RunStepsTests: XCTestCase {

    func testGroupedStepsDecodeInAgentOrder() throws {
        let json = """
            {"run_id":"run-1","groups":[
              {"agent":0,"steps":[
                {"call_id":"task-1","agent":0,"depth":0,"kind":"subagent_start",
                 "tool":"subagent","target":null,"outcome":"unknown","reason":null,
                 "counts":{},"started_at":"2026-12-14T00:00:00+00:00",
                 "duration_ms":null}]},
              {"agent":1,"steps":[
                {"call_id":"search-1","agent":1,"depth":1,"kind":"web_search",
                 "tool":"web_search","target":null,"outcome":"unknown","reason":null,
                 "counts":{},"started_at":"2026-12-14T00:00:01+00:00",
                 "duration_ms":null}]}]}
            """
        let decoded = try JSONDecoder().decode(RunSteps.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.groups.map(\.agent), [0, 1])
        XCTAssertEqual(runStepGroupTitle(agent: 0), "MAIN")
        XCTAssertEqual(runStepGroupTitle(agent: 1), "SUBAGENT 01")
        XCTAssertEqual(runStepGroupTitle(agent: 12), "SUBAGENT 12")
        let step = try XCTUnwrap(decoded.groups.last?.steps.first)
        XCTAssertEqual(
            runStepTitleText(for: step, locale: Locale(identifier: "tr")),
            "Web’de araştırdı"
        )
        XCTAssertEqual(runStepResultText(for: step, locale: Locale(identifier: "en")), "")
    }

    func testActivityRowCarriesStoredOutcome() throws {
        let json = """
            [{"id":"run-1","conversation_id":"chat-1","kind":"chat",
              "title":"YouTube'da arama yap","title_kind":"prompt","detail":"",
              "icon":"chat","time":"2026-12-14T00:00:00+00:00",
              "approval_id":null,"state":"finished","approval_summary":null,
              "error_code":null,"error_detail":null,"engine_title_kind":null,
              "actions":["started_subagent","browsed_web"],
              "conversation_title":null,"is_main_chat":true,
              "outcome":"Aramayı yaptım.","narrative":"Aramayı yaptım. Sonuç hazır."}]
            """
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.outcome, "Aramayı yaptım.")
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "tr")),
            "Aramayı yaptım."
        )
        XCTAssertEqual(
            runStatusText(for: item, locale: Locale(identifier: "tr")), "Tamamlandı"
        )
        XCTAssertEqual(item.actions.first, .startedSubagent)
    }
}
