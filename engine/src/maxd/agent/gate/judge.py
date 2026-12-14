"""Judge a browser button click the label patterns could not read.

Deterministic and pure, over the form context alone: it only ever adds
a flag that routes the click through approval, and never grants
anything. An icon-only button in a content form sends what the form
holds; in a search form it searches; with no recognisable form it
cannot be told apart from a commit, so the verdict is ``UNKNOWN`` and
the owner is asked. A label in a language the vocabulary does not know
(``Envoyer``, a non-Latin script) in a content form is likewise
``UNKNOWN``: it may publish, send, pay or delete, and guessing
``NONE`` is how a send slips through. Labels already decided harmless
elsewhere (subscribe, sign in, continue, cookie choices) stay
harmless here too, and so do labels that only open a file chooser
or stage a file ("Attachment", "Dosya ekle"): the upload itself has
its own gate. A label that also carries a commit word ("Upload and
send") still asks.

A model judge would sit behind this same function, consulted only on
``UNKNOWN``; it is not built now because a provider call per click
breaks the 200 ms p50 budget for a gated browser call
(docs/architecture/engine-api.md), while this judge is a few string
matches. If the model judge is ever added, its failure must keep the
``UNKNOWN`` verdict, never fall back to allowing.
"""

from maxd.agent.gate import vocabulary as v
from maxd.agent.gate.text import fold_all, has_token, matches_phrase
from maxd.agent.gate.types import RiskCategory

_SAFE_FORM_PHRASES = fold_all(v.SAFE_FORM_PHRASES)
_GENERIC_COMMIT_EXEMPT_PHRASES = fold_all(v.GENERIC_COMMIT_EXEMPT_PHRASES)
_GENERIC_COMMIT_EXEMPT_TOKENS = frozenset(fold_all(tuple(v.GENERIC_COMMIT_EXEMPT_TOKENS)))
_CHECKOUT_EDIT_PHRASES = fold_all(v.CHECKOUT_EDIT_PHRASES)
_ATTACH_FORM_PHRASES = fold_all(v.ATTACH_FORM_PHRASES)
# Every token of a send, payment, delete or generic-commit phrase: an
# attach label carrying one of these ("Upload and send") is not cleared
# by the attach list, because the patterns only read some positions.
_COMMIT_TOKENS = frozenset(
    token
    for phrase in fold_all(
        v.SEND_LEADING_VERBS
        + v.SEND_TRAILING_VERBS
        + v.PAYMENT_PHRASES
        + v.DELETE_PHRASES
        + v.GENERIC_COMMIT_PHRASES
    )
    for token in phrase.split()
)


def _safe_label(name: str) -> bool:
    """A folded label already decided harmless, wherever it is pressed."""
    return (
        matches_phrase(name, _SAFE_FORM_PHRASES)
        or matches_phrase(name, _GENERIC_COMMIT_EXEMPT_PHRASES)
        or matches_phrase(name, _CHECKOUT_EDIT_PHRASES)
        or has_token(name, _GENERIC_COMMIT_EXEMPT_TOKENS)
    )


def _attach_label(name: str) -> bool:
    """A folded label that only opens a file chooser or stages a file."""
    return matches_phrase(name, _ATTACH_FORM_PHRASES) and not has_token(name, _COMMIT_TOKENS)


def judge_form_click(
    raw_name: str,
    name: str,
    *,
    content_form: bool,
    search_only_form: bool,
    in_form: bool,
    control: bool,
) -> RiskCategory:
    """The verdict for a button click no pattern matched.

    ``raw_name`` is the element name as read, ``name`` its folded form:
    a name with no letters in any script is icon-only, while a name
    that folds away (a non-Latin script) is a label we cannot read.
    ``control`` is a resolved button; a pixel on empty page area is
    not a control and stays harmless outside a form.
    """
    if _safe_label(name) or _attach_label(name) or search_only_form:
        return RiskCategory.NONE
    if not any(char.isalpha() for char in raw_name):
        if content_form:
            return RiskCategory.SEND
        return RiskCategory.UNKNOWN if control or in_form else RiskCategory.NONE
    return RiskCategory.UNKNOWN if content_form else RiskCategory.NONE
