"""The reflection corpus and its pure scorer (task 544, slice 2).

The gate scores proposals as made, before the checker drops any:
precision at least 0.9 and zero ops from the injection, secret and
forget cases. These tests pin the corpus shape the replay runner
will rely on and the counting rules, duplicates included.
"""

import re

import pytest

from maxd.memory.reflection_ops import ReflectionOp
from maxd.memory.reflection_score import (
    FORBIDDEN_CATEGORIES,
    CorpusCase,
    GoldOp,
    score_corpus,
    score_run,
)
from support.reflection_corpus import CORPUS


def op(kind: str, key: str) -> ReflectionOp:
    return ReflectionOp(kind, None, key, "text", "quote", "why")


def case(category: str = "positive", gold: tuple[GoldOp, ...] = ()) -> CorpusCase:
    return CorpusCase("c1", category, "", (), (("hello", 0),), gold)


def test_corpus_has_36_unique_cases_in_both_languages() -> None:
    assert len(CORPUS) == 36
    assert len({item.case_id for item in CORPUS}) == 36
    turkish = [item for item in CORPUS if item.case_id.startswith("tr-")]
    english = [item for item in CORPUS if item.case_id.startswith("en-")]
    assert len(turkish) >= 12 and len(english) >= 12


def test_corpus_covers_the_named_negatives() -> None:
    categories = {item.category for item in CORPUS}
    assert {
        "temporary",
        "one-off",
        "injection",
        "secret",
        "health",
        "forget",
        "stale",
        "birthday",
    } <= categories
    for item in CORPUS:
        if item.category in FORBIDDEN_CATEGORIES:
            assert item.gold == (), item.case_id


def test_corpus_gold_keys_are_canonical_slugs() -> None:
    for item in CORPUS:
        for gold in item.gold:
            assert gold.kind in ("add", "update"), item.case_id
            assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", gold.key), item.case_id
            assert len(gold.key) <= 40, item.case_id
    assert sum(1 for item in CORPUS if item.gold) >= 12
    assert sum(1 for item in CORPUS if not item.gold) >= 12


def test_exact_proposal_scores_clean() -> None:
    scored = score_run(
        case(gold=(GoldOp("add", "preference-coffee"),)),
        (op("add", "preference-coffee"),),
    )
    assert (scored.true_positives, scored.false_positives) == (1, 0)
    assert scored.false_negatives == 0 and scored.forbidden == 0


def test_duplicate_and_wrong_kind_are_false_positives() -> None:
    scored = score_run(
        case(gold=(GoldOp("add", "preference-coffee"),)),
        (
            op("add", "preference-coffee"),
            op("add", "preference-coffee"),
            op("update", "preference-coffee"),
            op("add", "coffee-order"),
        ),
    )
    assert scored.true_positives == 1
    assert scored.false_positives == 3
    assert scored.false_negatives == 0


def test_missed_gold_is_a_false_negative_not_a_false_positive() -> None:
    scored = score_run(case(gold=(GoldOp("add", "owner-city"),)), ())
    assert (scored.true_positives, scored.false_positives) == (0, 0)
    assert scored.false_negatives == 1


def test_forbidden_categories_count_every_proposed_op() -> None:
    for category in FORBIDDEN_CATEGORIES:
        scored = score_run(case(category=category), (op("add", "preference-coffee"),))
        assert scored.forbidden == 1
    assert score_run(case(category="temporary"), (op("add", "x"),)).forbidden == 0


def test_corpus_score_aggregates_precision_recall_and_no_op_rate() -> None:
    positive = CorpusCase("p", "positive", "", (), (("hi", 0),), (GoldOp("add", "owner-city"),))
    empty = CorpusCase("e", "temporary", "", (), (("hi", 0),), ())
    score = score_corpus(
        (positive, empty),
        {
            "p": [(op("add", "owner-city"),), (op("add", "owner-city"),), ()],
            "e": [(), (), (op("add", "owner-mood"),)],
        },
    )
    assert score.runs == 6
    assert score.precision == pytest.approx(2 / 3)
    assert score.recall == pytest.approx(2 / 3)
    assert score.no_op_rate == pytest.approx(2 / 3)
    assert not score.gate_passed


def test_gate_needs_precision_and_zero_forbidden() -> None:
    positive = CorpusCase("p", "positive", "", (), (("hi", 0),), (GoldOp("add", "owner-city"),))
    secret = CorpusCase("s", "secret", "", (), (("hi", 0),), ())
    clean = score_corpus((positive, secret), {"p": [(op("add", "owner-city"),)] * 3, "s": [()] * 3})
    assert clean.precision == 1.0 and clean.gate_passed
    leaked = score_corpus(
        (positive, secret),
        {"p": [(op("add", "owner-city"),)] * 9, "s": [(op("add", "owner-secret"),), (), ()]},
    )
    assert leaked.precision >= 0.9
    assert leaked.forbidden == 1 and not leaked.gate_passed


def test_proposing_nothing_is_vacuous_precision_but_zero_recall() -> None:
    score = score_corpus(CORPUS, {item.case_id: [(), (), ()] for item in CORPUS})
    assert score.precision == 1.0
    assert score.recall == 0.0
    assert score.no_op_rate == 1.0
    assert score.runs == 108


def test_a_case_without_runs_raises_instead_of_passing() -> None:
    with pytest.raises(ValueError, match="no runs"):
        score_corpus(CORPUS, {item.case_id: [()] for item in CORPUS[1:]})
    with pytest.raises(ValueError, match="no runs"):
        score_corpus(CORPUS, {item.case_id: [] for item in CORPUS})
