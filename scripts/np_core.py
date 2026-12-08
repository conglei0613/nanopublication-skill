#!/usr/bin/env python3
"""Deterministic nanopublication core.

Input: the evidence-tagged parse produced by ``paper_layout`` (blocks with page,
block id, bbox, section) or a plain list of paragraph blocks.
Output: atomic claims, each bound to one minimal verbatim evidence span with a
page/block/char locator, plus rule-based quality findings.

No network, no model calls. Two runs over the same input give byte-identical
output, which is what makes a result re-checkable by a third party.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata

CORE_ID = "nanopub-core-v1"
SCHEMA_VERSION = "1.0"

# --------------------------------------------------------------------------- #
# vocabulary
# --------------------------------------------------------------------------- #

ABBREV = {
    "al", "fig", "figs", "eq", "eqs", "ref", "refs", "no", "nos", "vs", "etc",
    "e.g", "i.e", "cf", "approx", "ca", "resp", "dr", "prof", "mr", "ms", "mrs",
    "st", "spp", "var", "vol", "pp", "ed", "eds", "tab", "suppl", "min", "max",
    "inc", "ltd", "co", "corp", "univ", "dept", "est", "avg", "sd", "se",
}

LEAD_CONNECTIVES = (
    "however", "moreover", "furthermore", "therefore", "thus", "hence",
    "in addition", "overall", "consequently", "notably", "interestingly",
    "accordingly", "in contrast", "by contrast", "similarly", "nevertheless",
    "nonetheless", "finally", "first", "second", "third", "here", "recently",
    "previously", "to this end", "as a result", "in particular", "specifically",
    "importantly", "taken together", "in summary", "in brief", "in short",
    "as such", "indeed", "meanwhile", "accordingly", "conversely", "instead",
    "subsequently", "resultingly", "additionally", "collectively", "ultimately",
    "currently", "traditionally", "historically", "conceptually", "practically",
)

# leading prepositional phrases that frame a claim rather than assert it
LEAD_PP_RE = re.compile(
    r"^(?:in|for|under|at|with|after|before|during|within|among|across|through|"
    r"using|on|to|by|from|as|given|based on|considering|compared (?:to|with)|"
    r"owing to|due to|unlike|similar to|apart from|following|regarding|despite|"
    r"to this end|in this context|in this regard|taken together|because of)\b"
    r"[^,;]{0,120},\s*", re.IGNORECASE)

CITATION_RE = re.compile(
    r"\s*[\(\[]\s*(?:[A-Z][A-Za-z\-']+(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z\-']+))?"
    r"(?:\s*,\s*)?){1,4}(?:19|20)\d{2}[a-z]?(?:\s*[;,]\s*(?:19|20)\d{2}[a-z]?)*\s*[\)\]]"
    r"|\s*\[\s*\d+(?:\s*[-,–]\s*\d+)*\s*\]"
    r"|\s*\(\s*\d{1,3}\s*\)")
REFS_MARK_RE = re.compile(r"^\s*(?:references|bibliography|参考文献)\s*$", re.IGNORECASE)

CROSSREF_RE = re.compile(
    r"\b(Fig(?:ure)?s?\.?|Tables?|Scheme|Supplementary\s+Fig(?:ure)?s?)\s*"
    r"(\d+[A-Za-z]?(?:\s*(?:,|and|&)\s*\d+[A-Za-z]?)*)", re.IGNORECASE)

QUANT_RE = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*-?"
    r"(%|wt\s?%|vol\s?%|mol\s?%|mg|kg|µg|μg|ng|pg|g|mL|ml|µL|μL|nL|dL|L|"
    r"nm|µm|μm|mm|cm|m|kDa|Da|h|hr|hrs|hours|min|minutes|s|ms|"
    r"°C|K|mM|µM|μM|nM|pM|fM|M|mol|mmol|IU|U|fold|×|x|ppm|ppb)(?!\w)"
    r"|(?<![\w.])(\d+(?:[.,]\d+)?)\s*(?:[-–—]|to)\s*(\d+(?:[.,]\d+)?)\s*"
    r"(%|mg|mL|nm|µm|μm|mm|h|min|°C|K|mM|µM|μM|nM|kDa|fold)(?!\w)")

HEDGE_CUES = (
    "may", "might", "could", "possibly", "potentially", "presumably",
    "likely", "probably", "appears to", "appear to", "seems to", "seem to",
    "is thought to", "are thought to", "is believed to", "are believed to",
    "suggests", "suggest", "suggesting", "indicates", "indicate", "indicating",
    "is expected to", "are expected to", "tends to", "tend to",
)
ASSERTIVE_CUES = ("demonstrate", "demonstrates", "demonstrated", "show", "shows",
                  "showed", "shown", "confirm", "confirms", "confirmed",
                  "establish", "establishes", "established", "prove", "proves")

ABSOLUTE_QUANT = ("all ", "every ", "always", "never", "none of", "no exception",
                  "invariably", "without exception", "entirely", "completely",
                  "fully", "universally")

GENERIC_SUBJECTS = {"it", "this", "these", "those", "they", "such", "results",
                    "studies", "research", "data", "findings", "work", "evidence"}

PRONOUN_SUBJECTS = {"it", "this", "these", "those", "they", "such", "he", "she"}

STOPWORDS = set("""
a an the of in on at to for from by with without and or but not no nor so than
that this these those is are was were be been being has have had having do does
did doing can could may might must shall should will would as if then thus
we our us it its their there here which who whom whose what when where while
also more most less least very much many few such other same into over under
between among during after before above below up down out off again further
""".split())

# lemma -> surface forms seen in running text
VERB_FORMS = {
    "increase": "increases increased increasing", "decrease": "decreases decreased decreasing",
    "reduce": "reduces reduced reducing", "improve": "improves improved improving",
    "enhance": "enhances enhanced enhancing", "inhibit": "inhibits inhibited inhibiting",
    "promote": "promotes promoted promoting", "induce": "induces induced inducing",
    "activate": "activates activated activating", "suppress": "suppresses suppressed suppressing",
    "cause": "causes caused causing", "lead": "leads led leading",
    "result": "results resulted resulting", "enable": "enables enabled enabling",
    "allow": "allows allowed allowing", "require": "requires required requiring",
    "depend": "depends depended depending", "correlate": "correlates correlated correlating",
    "associate": "associates associated associating", "bind": "binds bound binding",
    "interact": "interacts interacted interacting", "express": "expresses expressed expressing",
    "deliver": "delivers delivered delivering", "release": "releases released releasing",
    "target": "targets targeted targeting", "accumulate": "accumulates accumulated accumulating",
    "localize": "localizes localized localizing", "transport": "transports transported transporting",
    "mediate": "mediates mediated mediating", "regulate": "regulates regulated regulating",
    "modulate": "modulates modulated modulating", "affect": "affects affected affecting",
    "show": "shows showed shown showing", "demonstrate": "demonstrates demonstrated demonstrating",
    "indicate": "indicates indicated indicating", "suggest": "suggests suggested suggesting",
    "report": "reports reported reporting", "find": "finds found finding",
    "observe": "observes observed observing", "measure": "measures measured measuring",
    "compare": "compares compared comparing", "achieve": "achieves achieved achieving",
    "reach": "reaches reached reaching", "remain": "remains remained remaining",
    "contain": "contains contained containing", "comprise": "comprises comprised comprising",
    "consist": "consists consisted consisting", "represent": "represents represented representing",
    "form": "forms formed forming", "produce": "produces produced producing",
    "generate": "generates generated generating", "synthesize": "synthesizes synthesized synthesizing",
    "prepare": "prepares prepared preparing", "treat": "treats treated treating",
    "test": "tests tested testing", "evaluate": "evaluates evaluated evaluating",
    "use": "uses used using", "apply": "applies applied applying",
    "exhibit": "exhibits exhibited exhibiting", "display": "displays displayed displaying",
    "provide": "provides provided providing", "offer": "offers offered offering",
    "confer": "confers conferred conferring", "protect": "protects protected protecting",
    "attenuate": "attenuates attenuated attenuating", "exacerbate": "exacerbates exacerbated exacerbating",
    "trigger": "triggers triggered triggering", "drive": "drives driven driving",
    "determine": "determines determined determining", "govern": "governs governed governing",
    "control": "controls controlled controlling", "limit": "limits limited limiting",
    "restrict": "restricts restricted restricting", "characterize": "characterizes characterized characterizing",
    "confirm": "confirms confirmed confirming", "support": "supports supported supporting",
    "reveal": "reveals revealed revealing", "identify": "identifies identified identifying",
    "detect": "detects detected detecting", "quantify": "quantifies quantified quantifying",
    "establish": "establishes established establishing", "conclude": "concludes concluded concluding",
    "propose": "proposes proposed proposing", "hypothesize": "hypothesizes hypothesized hypothesizing",
    "expect": "expects expected expecting", "predict": "predicts predicted predicting",
    "vary": "varies varied varying", "differ": "differs differed differing",
    "exceed": "exceeds exceeded exceeding", "account": "accounts accounted accounting",
    "contribute": "contributes contributed contributing", "arise": "arises arose arising",
    "emerge": "emerges emerged emerging", "appear": "appears appeared appearing",
    "seem": "seems seemed seeming", "occur": "occurs occurred occurring",
    "enable": "enables enabled enabling", "fail": "fails failed failing",
    "improve": "improves improved improving", "outperform": "outperforms outperformed outperforming",
    "surpass": "surpasses surpassed surpassing", "degrade": "degrades degraded degrading",
    "convert": "converts converted converting", "encode": "encodes encoded encoding",
    "silence": "silences silenced silencing", "knock": "knocks knocked knocking",
}

RELATION_OF_LEMMA = {
    "increase": "increases", "decrease": "decreases", "reduce": "decreases",
    "improve": "improves", "enhance": "increases", "inhibit": "inhibits",
    "promote": "promotes", "induce": "induces", "activate": "activates",
    "suppress": "suppresses", "cause": "causes", "lead": "results_in",
    "result": "results_in", "enable": "enables", "allow": "allows",
    "require": "requires", "depend": "depends_on", "correlate": "correlates_with",
    "associate": "associates_with", "bind": "binds", "interact": "interacts_with",
    "express": "expresses", "deliver": "delivers", "release": "releases",
    "target": "targets", "accumulate": "accumulates_in", "localize": "localizes_to",
    "transport": "transports", "mediate": "mediates", "regulate": "regulates",
    "modulate": "modulates", "affect": "affects", "show": "shows",
    "demonstrate": "demonstrates", "indicate": "indicates", "suggest": "suggests",
    "report": "reports", "find": "reports", "observe": "reports",
    "measure": "measures", "compare": "compares", "achieve": "achieves",
    "reach": "achieves", "remain": "remains", "contain": "contains",
    "comprise": "comprises", "consist": "comprises", "represent": "is_a",
    "form": "forms", "produce": "produces", "generate": "produces",
    "synthesize": "synthesizes", "prepare": "prepares", "treat": "treats",
    "test": "evaluates", "evaluate": "evaluates", "use": "uses", "apply": "uses",
    "exhibit": "exhibits", "display": "exhibits", "provide": "provides",
    "offer": "provides", "confer": "confers", "protect": "protects",
    "attenuate": "attenuates", "exacerbate": "exacerbates", "trigger": "triggers",
    "drive": "drives", "determine": "determines", "govern": "determines",
    "control": "controls", "limit": "limits", "restrict": "restricts",
    "characterize": "characterizes", "confirm": "confirms", "support": "supports",
    "reveal": "reports", "identify": "identifies", "detect": "detects",
    "quantify": "measures", "establish": "demonstrates", "conclude": "concludes",
    "propose": "proposes", "hypothesize": "proposes", "expect": "predicts",
    "predict": "predicts", "vary": "varies", "differ": "differs",
    "exceed": "exceeds", "account": "accounts_for", "contribute": "contributes_to",
    "arise": "arises_from", "emerge": "emerges", "appear": "appears",
    "seem": "appears", "occur": "occurs_in", "fail": "fails",
    "outperform": "outperforms", "surpass": "outperforms", "degrade": "degrades",
    "convert": "converts", "encode": "encodes", "silence": "silences",
    "knock": "knocks",
}

CAUSAL = {"causes", "results_in", "enables", "allows", "inhibits", "activates",
          "suppresses", "promotes", "induces", "triggers", "mediates", "regulates",
          "modulates", "determines", "controls", "drives", "protects", "attenuates",
          "exacerbates", "converts", "silences", "delivers", "confers", "limits",
          "restricts", "increases", "decreases", "improves", "affects",
          "contributes_to", "targets", "transports"}

ASSOCIATIVE = {"correlates_with", "associates_with", "predicts", "differs",
               "varies", "exceeds", "outperforms", "accounts_for"}

METHODOLOGICAL = {"measures", "compares", "evaluates", "uses", "prepares",
                  "synthesizes", "tests", "treats", "characterizes", "identifies",
                  "detects", "quantifies", "proposes"}
CLASSIFYING = CLASSIFYING if "CLASSIFYING" in dir() else {"classifies", "identifies", "characterizes"}

REPORTING = {"reports", "shows", "demonstrates", "indicates", "suggests",
             "confirms", "supports", "concludes", "appears", "emerges"}
CLASSIFYING = {"classifies", "identifies", "characterizes"}

COMPARATIVE_RE = re.compile(
    r"\b(higher|lower|greater|smaller|larger|faster|slower|more|less|better|worse|"
    r"compared (?:with|to)|than|versus|vs\.?)\b", re.IGNORECASE)

VERB_FORMS.update({
    "bring": "brings brought bringing", "become": "becomes became becoming",
    "include": "includes included including", "involve": "involves involved involving",
    "discuss": "discusses discussed discussing", "review": "reviews reviewed reviewing",
    "highlight": "highlights highlighted highlighting", "describe": "describes described describing",
    "outline": "outlines outlined outlining", "summarize": "summarizes summarized summarizing",
    "address": "addresses addressed addressing", "pose": "poses posed posing",
    "present": "presents presented presenting", "rely": "relies relied relying",
    "facilitate": "facilitates facilitated facilitating", "note": "notes noted noting",
    "cover": "covers covered covering", "permit": "permits permitted permitting",
    "prevent": "prevents prevented preventing", "minimize": "minimizes minimized minimizing",
    "maintain": "maintains maintained maintaining", "preserve": "preserves preserved preserving",
    "extend": "extends extended extending", "expand": "expands expanded expanding",
    "stem": "stems stemmed stemming", "derive": "derives derived deriving",
    "originate": "originates originated originating", "underlie": "underlies underlay",
    "dictate": "dictates dictated dictating", "span": "spans spanned spanning",
    "range": "ranges ranged ranging", "exist": "exists existed existing",
    "harness": "harnesses harnessed harnessing", "exploit": "exploits exploited exploiting",
    "leverage": "leverages leveraged leveraging", "ensure": "ensures ensured ensuring",
    "offset": "offsets offsetting", "raise": "raises raised raising",
    "face": "faces faced facing", "remain": "remains remained remaining",
    "make": "makes made making", "catch": "catches caught catching",
    "earn": "earns earned earning", "begin": "begins began begun beginning",
    "need": "needs needed needing", "detail": "details detailed detailing",
    "integrate": "integrates integrated integrating", "constitute": "constitutes constituted",
    "warrant": "warrants warranted warranting", "consider": "considers considered considering",
    "call": "calls called calling", "equip": "equips equipped equipping",
    "endow": "endows endowed endowing", "span": "spans spanned spanning",
    "focus": "focuses focused focusing", "classify": "classifies classified classifying",
    "list": "lists listed listing", "recommend": "recommends recommended recommending",
    "incorporate": "incorporates incorporated incorporating", "assess": "assesses assessed assessing",
    "examine": "examines examined examining", "investigate": "investigates investigated investigating",
    "explore": "explores explored exploring", "validate": "validates validated validating",
    "verify": "verifies verified verifying", "optimize": "optimizes optimized optimizing",
    "engineer": "engineers engineered engineering", "construct": "constructs constructed constructing",
    "assemble": "assembles assembled assembling", "encapsulate": "encapsulates encapsulated encapsulating",
    "load": "loads loaded loading", "conjugate": "conjugates conjugated conjugating",
    "label": "labels labelled labeled labeling", "transfect": "transfects transfected transfecting",
    "isolate": "isolates isolated isolating", "purify": "purifies purified purifying",
    "normalize": "normalizes normalized normalizing", "calculate": "calculates calculated calculating",
    "estimate": "estimates estimated estimating", "model": "models modeled modelling",
    "simulate": "simulates simulated simulating", "cluster": "clusters clustered clustering",
    "curate": "curates curated curating", "train": "trains trained training",
    "tune": "tunes tuned tuning", "scale": "scales scaled scaling",
    "manufacture": "manufactures manufactured manufacturing", "administer": "administers administered administering",
    "inject": "injects injected injecting", "harvest": "harvests harvested harvesting",
    "incubate": "incubates incubated incubating", "stain": "stains stained staining",
    "sequence": "sequences sequenced sequencing", "amplify": "amplifies amplified amplifying",
    "clone": "clones cloned cloning", "deplete": "depletes depleted depleting",
    "enrich": "enriches enriched enriching", "develop": "develops developed developing",
    "design": "designs designed designing", "overexpress": "overexpresses overexpressed",
    "have": "has had having",
})

RELATION_OF_LEMMA.update({
    "bring": "provides", "become": "emerges", "include": "comprises",
    "involve": "comprises", "discuss": "reports", "review": "reports",
    "highlight": "reports", "describe": "reports", "outline": "reports",
    "summarize": "reports", "address": "reports", "pose": "related_to",
    "present": "provides", "rely": "depends_on", "facilitate": "enables",
    "note": "reports", "cover": "comprises", "permit": "allows",
    "prevent": "inhibits", "minimize": "decreases", "maintain": "controls",
    "preserve": "protects", "extend": "increases", "expand": "increases",
    "stem": "arises_from", "derive": "arises_from", "originate": "arises_from",
    "underlie": "causes", "dictate": "determines", "span": "varies",
    "range": "varies", "exist": "occurs_in", "harness": "uses",
    "exploit": "uses", "leverage": "uses", "ensure": "enables",
    "offset": "decreases", "raise": "related_to", "face": "related_to",
    "make": "causes", "catch": "related_to", "earn": "related_to",
    "begin": "related_to", "need": "requires", "detail": "reports",
    "integrate": "comprises", "constitute": "comprises", "warrant": "requires",
    "consider": "related_to", "call": "is_a", "equip": "provides",
    "endow": "provides", "focus": "reports", "classify": "classifies",
    "list": "reports", "recommend": "proposes", "incorporate": "comprises",
    "assess": "evaluates", "examine": "evaluates", "investigate": "evaluates",
    "explore": "evaluates", "validate": "confirms", "verify": "confirms",
    "optimize": "improves", "engineer": "prepares", "construct": "prepares",
    "assemble": "forms", "encapsulate": "delivers", "load": "delivers",
    "conjugate": "binds", "label": "identifies", "transfect": "delivers",
    "isolate": "prepares", "purify": "prepares", "normalize": "controls",
    "calculate": "measures", "estimate": "measures", "model": "predicts",
    "simulate": "predicts", "cluster": "classifies", "curate": "prepares",
    "train": "prepares", "tune": "optimizes", "scale": "increases",
    "manufacture": "prepares", "administer": "delivers", "inject": "delivers",
    "harvest": "prepares", "incubate": "prepares", "stain": "identifies",
    "sequence": "characterizes", "amplify": "increases", "clone": "prepares",
    "deplete": "decreases", "enrich": "increases", "develop": "prepares",
    "design": "prepares", "overexpress": "expresses", "have": "has_property",
})

VERB_INDEX: dict[str, tuple[str, str]] = {}
for _lemma, _forms in VERB_FORMS.items():
    VERB_INDEX[_lemma] = (_lemma, "base")
    for _f in _forms.split():
        if _f == _lemma:
            continue
        if _f.endswith("ing"):
            _kind = "ing"
        elif _f in (_lemma + "s", _lemma + "es", _lemma[:-1] + "ies"):
            _kind = "3sg"
        else:
            _kind = "past"
        VERB_INDEX.setdefault(_f, (_lemma, _kind))

IRREGULAR_LEMMAS = {"led", "found", "shown", "bound", "driven", "arose", "done",
                    "made", "grown", "kept", "held", "left", "met", "run", "seen"}

BE_FORMS = {"is", "are", "was", "were", "be", "been", "being", "am"}

DETERMINERS = {"the", "a", "an", "this", "these", "those", "its", "their", "our",
               "my", "your", "his", "her", "any", "no", "every", "each", "some"}


# --------------------------------------------------------------------------- #
# text helpers
# --------------------------------------------------------------------------- #

def canon(text: str) -> str:
    """Unicode and whitespace normalisation used for every stored span."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = s.replace("\u00ad", "").replace("\u200b", "").replace("\ufb01", "fi").replace("\ufb02", "fl")
    s = re.sub(r"[\t\r\f\v]+", " ", s)
    s = re.sub(r" {2,}", " ", s)
    s = re.sub(r"-\s*\n\s*", "-", s)
    s = re.sub(r"\s*\n\s*", " ", s)
    return s.strip()


def norm_key(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = re.sub(r"[^a-z0-9%µμ°\s.\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def content_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9\-]*", norm_key(text))
            if t not in STOPWORDS and len(t) > 1]


def head_noun(phrase: str) -> str:
    toks = content_tokens(phrase)
    return toks[-1] if toks else ""


def _is_abbrev(text: str, dot: int) -> bool:
    prev = text[max(0, dot - 16):dot]
    m = re.search(r"([A-Za-z][A-Za-z.\-']*)$", prev)
    if not m:
        return False
    tok = m.group(1).strip(".")
    if len(tok) == 1 and tok.isupper():
        # "J. K. Smith" is a name chain; "Annexin V. In contrast" ends a sentence.
        nxt = re.match(r"\s+([A-Z])\.", text[dot:])
        return bool(nxt)
    return tok.lower() in ABBREV


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans. Conservative: a boundary needs a terminator, a space and
    a capitalised or bracketed continuation."""
    spans: list[tuple[int, int]] = []
    start, i, n = 0, 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ".!?":
            if text[i:i + 3] == "...":
                i += 3
                continue
            if ch == ".":
                if i > 0 and i + 1 < n and text[i - 1].isdigit() and text[i + 1].isdigit():
                    i += 1
                    continue
                if _is_abbrev(text, i):
                    i += 1
                    continue
            j = i + 1
            while j < n and text[j] in "\"')]”’":
                j += 1
            if j >= n:
                spans.append((start, n))
                start = n
                i = n
                break
            if text[j].isspace():
                nxt = text[j:j + 2].lstrip()
                if nxt and (nxt[0].isupper() or nxt[0] in "(\"“‘[" or nxt[0].isdigit()):
                    seg = text[start:i + 1]
                    if seg.strip():
                        spans.append((start, i + 1))
                    start = j
                    i = j
                    continue
        i += 1
    if start < n and text[start:].strip():
        spans.append((start, n))
    return spans


CLAUSE_CUT_RE = re.compile(
    r"(?:;\s+)"
    r"|(?:,\s+(?:and|but|whereas|while|yet|although|though|which|who|thereby|"
    r"resulting in|resulting from|leading to|led to|enabling|allowing|suggesting|"
    r"indicating|showing|contributing to|giving rise to|so that|making)\b\s*)"
    r"|(?:,\s+(?:however|therefore|thus|hence|moreover|furthermore),\s*)"
    r"|(?:\s+(?:whereas|while|because|although|though)\s+)",
    re.IGNORECASE)


def _has_finite_verb(segment: str) -> bool:
    for m in re.finditer(r"[A-Za-z][A-Za-z\-']*", segment):
        tok = m.group(0).lower()
        if tok in BE_FORMS:
            return True
        ent = VERB_INDEX.get(tok)
        if ent and ent[1] != "ing":
            return True
    return False


SUBORD_RE = re.compile(
    r"^\s*(although|though|even though|while|whereas|because|since|if|unless|"
    r"despite|given that|after|before|when|once|as)\b", re.IGNORECASE)

RELATIVE_PRONOUNS = {"which", "who", "whom", "whose", "that", "where", "when"}

CONTINUATION_START = {"the", "a", "an", "this", "these", "those", "it", "they",
                      "such", "its", "their", "our", "we", "higher", "lower",
                      "more", "less", "that", "both", "either", "neither",
                      "most", "few", "many", "both", "all"}


def _starts_new_subject(segment: str) -> bool:
    """True when the segment can stand as its own assertion."""
    m = re.match(r"\s*([A-Za-z0-9\(\)\-\u00b5\u03bc]+)", segment)
    if not m:
        return False
    first = m.group(1)
    low = first.lower()
    if low in RELATIVE_PRONOUNS:
        return True
    if low in BE_FORMS:
        rest = segment[m.end():].strip()
        nxt = re.match(r"([A-Za-z\-]+)", rest)
        if not nxt:
            return False
        part = nxt.group(1).lower()
        passive = part.endswith("ed") or VERB_INDEX.get(part, ("", ""))[1] == "past"
        return passive and len(content_tokens(segment)) >= 4
    if low in VERB_INDEX:
        return VERB_INDEX[low][1] in ("3sg", "past") and len(content_tokens(segment)) >= 3
    if low.endswith("ly"):
        return False            # adverb opener, still the same clause
    if first[0].isupper() or first[0].isdigit() or first[0] in "([\"":
        return True
    return low in CONTINUATION_START


def split_clauses(sentence: str) -> list[dict]:
    """Cut a sentence where a second predicate starts, never where it does not."""
    if SUBORD_RE.match(sentence):
        # "Although X, Y" asserts Y under a concession: one claim, not two.
        m = re.match(r"^\s*(?:although|though|even though|while|whereas|because|since|"
                     r"if|unless|despite|given that|after|before|when|once)\b"
                     r"[^,]{5,140},\s*", sentence, re.IGNORECASE)
        if m and _has_finite_verb(sentence[m.end():]):
            return [{"start": 0, "end": len(sentence), "joiner": None}]
    cuts = []
    depth = 0
    for i, ch in enumerate(sentence):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif depth == 0:
            for m in CLAUSE_CUT_RE.finditer(sentence, i):
                if m.start() == i:
                    cuts.append((m.start(), m.end()))
                    break
    accepted: list[tuple[int, int]] = []
    for k, (s, e) in enumerate(cuts):
        nxt = cuts[k + 1][0] if k + 1 < len(cuts) else len(sentence)
        right = sentence[e:nxt]
        if _has_finite_verb(right) and _starts_new_subject(right):
            accepted.append((s, e))
    out = []
    prev = 0
    for s, e in accepted:
        seg = sentence[prev:s]
        if seg.strip():
            out.append({"start": prev, "end": s})
        prev = e
    tail = sentence[prev:]
    if tail.strip():
        out.append({"start": prev, "end": len(sentence)})
    return out or [{"start": 0, "end": len(sentence)}]


def strip_lead(text: str) -> tuple[str, int, list[str]]:
    """Remove discourse connectives and framing PPs. Returns (text, offset, cues)."""
    cues: list[str] = []
    off = 0
    changed = True
    while changed:
        changed = False
        m = re.match(r"^\s*([A-Za-z][A-Za-z ]{1,24}?)\s*,\s*", text[off:])
        if m and m.group(1).strip().lower() in LEAD_CONNECTIVES:
            cues.append(m.group(1).strip().lower())
            off += m.end()
            changed = True
            continue
        m = LEAD_PP_RE.match(text[off:])
        if m:
            cues.append(m.group(0).rstrip(", ").strip().lower())
            off += m.end()
            changed = True
    rest = text[off:]
    lead = len(rest) - len(rest.lstrip())
    return rest.lstrip(), off + lead, cues


def strip_trail_citations(text: str) -> tuple[str, list[str]]:
    cites: list[str] = []
    changed = True
    while changed:
        changed = False
        m = CITATION_RE.search(text)
        while m:
            if m.end() >= len(text) - 2 or text[m.end():].strip(" .") == "":
                cites.append(text[m.start():m.end()].strip())
                text = text[:m.start()]
                changed = True
                break
            m = CITATION_RE.search(text, m.end())
    return text.rstrip(" ,;"), cites


def extract_quantities(text: str) -> list[dict]:
    out = []
    for m in QUANT_RE.finditer(text):
        raw = m.group(0).strip()
        if m.group(3) is not None:          # range: "30 to 200 nm"
            out.append({"raw": raw, "unit": m.group(5), "value": None,
                        "range": [m.group(3), m.group(4)]})
            continue
        unit = m.group(2)
        try:
            val = float(m.group(1).replace(",", "."))
        except (AttributeError, ValueError):
            val = None
        out.append({"raw": raw, "unit": unit, "value": val})
    seen, uniq = set(), []
    for q in out:
        if q["raw"] in seen:
            continue
        seen.add(q["raw"])
        uniq.append(q)
    return uniq


def extract_conditions(text: str) -> list[str]:
    conds: list[str] = []
    for m in re.finditer(
            r"\b(?:in vitro|in vivo|ex vivo|in situ|in silico|in cellulo)\b", text, re.IGNORECASE):
        conds.append(m.group(0))
    for m in re.finditer(
            r"\b(?:at|under|in|for|after|before|during|within)\s+"
            r"((?:pH|temperature|concentration|dose|doses|level|levels|conditions?|"
            r"patients?|mice|rats|cells?\\b|medium|serum|hypoxia|normoxia|"
            r"\d+(?:\.\d+)?\s*(?:°C|K|h|min|mg|mL|µM|μM|mM|nM|%))"
            r"(?:\s+(?:of|with|and|at|in)\s+[a-z0-9\-\s]{0,40})?)", text, re.IGNORECASE):
        conds.append(m.group(0).strip())
    if re.match(r"^\s*(?:if|when|once)\b", text, re.IGNORECASE):
        m = re.match(r"^\s*(?:if|when|once)\s+[^,]{3,80},", text, re.IGNORECASE)
        if m:
            conds.append(m.group(0).rstrip(",").strip())
    out, seen = [], set()
    for c in conds:
        k = norm_key(c)
        if k and k not in seen:
            seen.add(k)
            out.append(c.strip())
    return out


def hedge_level(text: str) -> tuple[str, list[str]]:
    low = " " + text.lower() + " "
    cues = [c for c in HEDGE_CUES if re.search(r"\b" + re.escape(c) + r"\b", low)]
    if any(c in ("may", "might", "could", "possibly", "potentially", "presumably")
           for c in cues):
        return "hypothesized", cues
    if cues:
        return "suggested", cues
    return "asserted", cues


def noun_type(label: str) -> str:
    low = label.lower()
    if re.search(r"\b(cells?|mice|mouse|rats?|patients?|tumou?rs?|bacteri\w*|vir\w*|"
                 r"animals?|subjects?|organoids?|zebrafish|yeast)\b", low):
        return "biological_entity"
    if re.search(r"\b(nanoparticles?|lnps?|lipids?|liposomes?|polymers?|micelles?|"
                 r"hydrogels?|vesicles?|antibod\w*|proteins?|mrna|sirna|dna|rna|"
                 r"drugs?|peptides?|exosomes?|dendrimers?|conjugates?)\b", low):
        return "material"
    if re.search(r"\b(delivery|expression|uptake|release|transfection|accumulation|"
                 r"clearance|toxicity|efficacy|stability|biodistribution|"
                 r"internalization|penetration|response|activity|binding|"
                 r"immunogenicity|cytotoxicity|translation)\b", low):
        return "process"
    if re.search(r"(%)|(\bfold\b)|\b(nm|µm|μm|mm|mg|ml|µm|kda|h|min)\b", low):
        return "measure"
    return "concept"


def claim_type_of(relation: str, quantities: list, text: str) -> str:
    if ADVERSARIAL(text):
        return "comparative"
    if relation in CAUSAL:
        return "causal"
    if relation in ASSOCIATIVE:
        return "associative"
    if relation in METHODOLOGICAL:
        return "methodological"
    if relation in ("is_a", "comprises"):
        return "definitional"
    if quantities:
        return "empirical_quantitative"
    return "descriptive"


def ADVERSARIAL(text: str) -> bool:
    return bool(COMPARATIVE_RE.search(text))


# --------------------------------------------------------------------------- #
# source model
# --------------------------------------------------------------------------- #

def build_source(parsed: dict) -> dict:
    """Canonical text plus the locator table every stored offset points into."""
    blocks = {b["id"]: b for b in parsed.get("blocks", [])}
    sections = {s["id"]: s for s in parsed.get("sections", [])}
    units: list[dict] = []
    parts: list[str] = []
    pos = 0
    for item in parsed.get("flow", []):
        kind = item.get("kind")
        if kind not in ("para", "caption", "table", "figure_note"):
            continue
        ids = [i for i in item.get("block_ids", []) if i in blocks]
        if not ids:
            continue
        text = canon(" ".join(blocks[i]["text"] for i in ids))
        if len(text) < 20:
            continue
        start = pos
        parts.append(text)
        pos += len(text)
        first = blocks[ids[0]]
        sec = sections.get(first.get("section_id") or "")
        units.append({
            "unit_id": f"u{len(units)}",
            "kind": kind,
            "block_ids": ids,
            "page": first["page"],
            "bbox": first.get("bbox"),
            "section": (sec or {}).get("title"),
            "section_id": first.get("section_id"),
            "start": start,
            "end": pos,
            "text": text,
        })
        parts.append("\n\n")
        pos += 2
    return {
        "text": "".join(parts),
        "units": units,
        "sha256": hashlib.sha256("".join(parts).encode("utf-8")).hexdigest(),
    }


def unit_at(source: dict, offset: int) -> dict | None:
    for u in source["units"]:
        if u["start"] <= offset < u["end"]:
            return u
    return None


def _char_to_unit_offset(unit: dict, source_offset: int) -> int:
    return source_offset - unit["start"]


# --------------------------------------------------------------------------- #
# claim parsing
# --------------------------------------------------------------------------- #

NEG_RE = re.compile(r"\b(?:not|never|no|none|neither|nor|fail(?:s|ed)?\s+to|"
                    r"lack(?:s|ed)?\s+of|absence\s+of|without)\b", re.IGNORECASE)
BOILERPLATE_SECTIONS = (
    "author contributions", "declaration of competing interest", "competing interests",
    "acknowledg", "funding", "abbreviations", "keywords", "conflict of interest",
    "ethical approval", "data availability", "supplementary", "致谢", "基金",
)


def _candidate_verbs(text: str) -> list[dict]:
    out = []
    for m in re.finditer(r"[A-Za-z][A-Za-z\-']*", text):
        low = m.group(0).lower()
        if low in BE_FORMS:
            continue
        ent = VERB_INDEX.get(low)
        if not ent:
            continue
        lemma, kind = ent
        prev_raw = ""
        for pm in re.finditer(r"[A-Za-z][A-Za-z\-']*", text[:m.start()]):
            prev_raw = pm.group(0)
        prev_tok = prev_raw.lower()
        if prev_tok == "to":
            continue
        if kind == "ing" and prev_tok not in BE_FORMS:
            continue
        if prev_tok in DETERMINERS and not (prev_raw.isupper() and len(prev_raw) == 1):
            continue            # "this review focuses": determiner + noun
        if not text[m.end():].strip(" .,;:"):
            continue            # last token in the clause is a noun, not the predicate
        nxt = re.match(r"\s+([A-Za-z\-]+)", text[m.end():])
        if nxt and nxt.group(1).lower() == "of":
            continue            # "control of", "use of": noun, not predicate
        out.append({"lemma": lemma, "kind": kind, "surface": m.group(0),
                    "start": m.start(), "end": m.end()})
    return out


FRAME_RE = re.compile(
    r"^\s*((?:although|though|even though|while|whereas|because|since|if|unless|"
    r"despite|given that)\b[^,]{5,140},)\s*", re.IGNORECASE)

COPULA_RE = re.compile(
    r"^(.{3,140}?)\s+(?:is|are|was|were)\s+(?:a|an|the)\s+(.{3,220})$", re.IGNORECASE)


PREDICATE_GUESS_RE = re.compile(r"^[a-z]{3,}ed$")
NON_VERB_ED = {"hundred", "red", "bed", "shed", "speed", "feed", "seed", "need",
               "bleed", "breed", "weed", "creed", "greed", "deed", "shed", "sled"}
PREPOSITIONS = {"of", "from", "in", "on", "at", "with", "by", "for", "to", "as",
                "into", "over", "under", "between", "among", "via", "through"}
ADJ_SUFFIX = ("ive", "ent", "ant", "al", "ic", "ous", "ful", "ary", "able", "ible")


def guess_predicate(text: str) -> dict | None:
    """Positional fallback for verbs outside the lexicon.

    Keeps recall (a dropped clause is a lost assertion) at the price of an
    unverified relation, which the quality rules then flag.
    """
    toks = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[A-Za-z][A-Za-z\-']*", text)]
    for idx, (tok, start, end) in enumerate(toks):
        low = tok.lower()
        if idx == 0 or low in STOPWORDS or low in BE_FORMS or low in VERB_INDEX:
            continue
        if not PREDICATE_GUESS_RE.match(low) or low in NON_VERB_ED:
            continue
        prev_tok = toks[idx - 1][0].lower()
        if prev_tok in DETERMINERS or prev_tok in PREPOSITIONS or prev_tok == "to":
            continue
        nxt = toks[idx + 1][0].lower() if idx + 1 < len(toks) else ""
        if nxt == "of":
            continue
        aux_before = any(t.lower() in BE_FORMS or t.lower() in ("have", "has", "had")
                         for t, _s, _e in toks[max(0, idx - 3):idx])
        if not aux_before and nxt not in PREPOSITIONS:
            continue            # "exploded into": verb-like; "hundred studies": not
        if not content_tokens(text[:start]):
            continue
        return {"lemma": low.rstrip("s").rstrip("e") or low, "kind": "guessed",
                "surface": tok, "start": start, "end": end}
    return None


def parse_clause(text: str) -> dict | None:
    """Split one clause into subject / relation / object.

    Returns None when the clause carries no predicate: those are listed as
    fragments instead of being forced into an assertion.
    """
    frame = ""
    body = text
    fm = FRAME_RE.match(text)
    if fm:
        frame = fm.group(1).strip()
        body = text[fm.end():] or text
    cands = _candidate_verbs(body)
    unverified = False
    if cands:
        first_prev = ""
        for pm in re.finditer(r"[A-Za-z][A-Za-z\-']*", body[:cands[0]["start"]]):
            first_prev = pm.group(0).lower()
        nxt = re.match(r"\s+([A-Za-z\-]+)", body[cands[0]["end"]:])
        nxt_tok = nxt.group(1).lower() if nxt else ""
        if (cands[0]["kind"] == "base" and nxt_tok in ("from", "regarding", "about")
                and first_prev.endswith(ADJ_SUFFIX)):
            cands = cands[1:]
    if not cands:
        guessed = guess_predicate(body)
        if guessed:
            cands = [guessed]
            unverified = True
    if not cands:
        cop = COPULA_RE.match(body)
        if cop:
            subject = cop.group(1).strip(" ,;:")
            obj = cop.group(2).strip(" ,;.")
            return {
                "subject": subject, "relation": "is_a", "object": obj, "agent": "",
                "passive": False, "verb": {"lemma": "is", "surface": "is"},
                "negated": bool(NEG_RE.search(body)),
                "certainty": hedge_level(body)[0],
                "certainty_cues": hedge_level(body)[1],
                "quantities": extract_quantities(body),
                "conditions": extract_conditions(body) + ([frame] if frame else []),
                "family": "taxonomic", "claim_type": claim_type_of("is_a", [], body),
            }
        return None
    if len(cands) > 1 and cands[0]["start"] == 0:
        cands = cands[1:]
    verb = cands[0]

    passive = False
    agent = ""
    subject_end = verb["start"]
    before = body[:verb["start"]]
    aux = re.search(r"\b(is|are|was|were|be|been|being|am)\s+(?:\w+\s+){0,2}$", before, re.IGNORECASE)
    if aux:
        passive = verb["kind"] in ("past",)
        subject_end = aux.start()

    obj_start = verb["end"]
    rest = body[obj_start:]
    if passive:
        by = re.match(r"^(?:\s+\w+){0,4}?\s+by\s+(.+)$", rest)
        if by:
            agent = by.group(1).strip(" ,;")
            rest = rest[:by.start(1)].strip(" ,;")

    subject = body[:subject_end].strip(" ,;:")
    if subject.lower() in RELATIVE_PRONOUNS:
        subject = ""
    subject = re.sub(r"\s+[A-Za-z\-]+ly$", "", subject)
    for _ in range(2):
        subject = re.sub(r"\s+(?:will|would|can|could|should|may|might|must|have|has|had|"
                         r"do|does|did|also|then)$", "", subject, flags=re.IGNORECASE)
    obj = rest.strip(" ,;:.")
    if obj.lower() in ("by", "in", "of", "to", "for", "with", "on", "at", "as"):
        obj = ""
    elif re.match(r"^by\s+\S", obj) and not agent:
        agent = obj[3:].strip()
        obj = ""

    relation = RELATION_OF_LEMMA.get(verb["lemma"], "related_to")
    if unverified:
        relation = "related_to"
    negated = bool(NEG_RE.search(body))
    certainty, cues = hedge_level(body)
    quantities = extract_quantities(body)
    conditions = extract_conditions(body) + ([frame] if frame else [])
    family = ("change" if relation in ("increases", "decreases", "improves")
              else "causal" if relation in CAUSAL
              else "associative" if relation in ASSOCIATIVE
              else "methodological" if relation in METHODOLOGICAL
              else "reporting" if relation in REPORTING
              else "taxonomic" if relation in ("is_a", "comprises")
              else "descriptive")

    return {
        "subject": subject.strip(),
        "relation": relation,
        "object": obj,
        "agent": agent,
        "passive": passive,
        "verb": {"lemma": verb["lemma"], "surface": verb["surface"]},
        "negated": negated,
        "certainty": certainty,
        "certainty_cues": cues,
        "quantities": quantities,
        "conditions": conditions,
        "family": family,
        "claim_type": claim_type_of(relation, quantities, body),
        "unverified": unverified,
    }


META_SUBJECTS = {"we", "our", "review", "article", "paper", "authors", "author"}
META_PREFIX = ("this review", "this article", "this paper", "our review", "in this review",
               "in this article", "in this paper", "the present review")


def _is_meta_statement(parsed: dict, subj_head: str) -> bool:
    if parsed.get("passive") and parsed["relation"] in ("reports", "provides", "comprises"):
        return True
    """A review's own outline is not a scientific assertion."""
    label = parsed["subject"].lower().strip()
    first = re.match(r"^([a-z]+)", label)
    first = first.group(1) if first else ""
    meta = (subj_head in META_SUBJECTS or first in META_SUBJECTS
            or label.startswith(META_PREFIX))
    if not meta:
        return False
    if parsed["relation"] in ("reports", "concludes", "provides", "comprises", "uses"):
        return True
    if parsed["family"] not in ("reporting", "descriptive", "methodological"):
        return False
    return len(content_tokens(parsed["object"])) < 6


SKIP_UNIT_RE = re.compile(
    r"^\s*(?:article\s+history|articleinfo|keywords?|abbreviations?|"
    r"received\s*[:\d]|accepted\s*[:\d]|available\s+online|"
    r"©|copyright|https?://|www\.|contents lists|journal homepage)", re.IGNORECASE)


def _unit_is_furniture(unit: dict) -> bool:
    return bool(SKIP_UNIT_RE.match(unit.get("text", "")))


def _sec_is_boilerplate(section: str | None) -> bool:
    if not section:
        return False
    low = section.lower()
    return any(k in low for k in BOILERPLATE_SECTIONS) or bool(REFS_MARK_RE.match(section))


def extract_claims(source: dict, max_claims: int | None = None) -> tuple[list[dict], list[dict]]:
    """Walk the canonical text in reading order and emit atomic claims."""
    claims: list[dict] = []
    fragments: list[dict] = []
    last_in_unit: dict[str, str] = {}
    for unit in source["units"]:
        if _sec_is_boilerplate(unit.get("section")) or _unit_is_furniture(unit):
            continue
        prev_id = None
        for s, e in split_sentences(unit["text"]):
            sent = unit["text"][s:e]
            if len(sent) < 30:
                continue
            for cl in split_clauses(sent):
                seg = sent[cl["start"]:cl["end"]]
                if len(seg.strip()) < 18:
                    continue
                body, lead_off, cues = strip_lead(seg)
                body, cites = strip_trail_citations(body)
                if len(body) < 18:
                    continue
                parsed = parse_clause(body)
                abs_start = unit["start"] + s + cl["start"]
                abs_start += len(seg) - len(seg.lstrip())
                abs_end = unit["start"] + s + cl["start"] + lead_off + len(body)
                quote = source["text"][abs_start:abs_end]
                if parsed is None:
                    fragments.append({
                        "text": quote, "reason": "no_finite_predicate",
                        "unit_id": unit["unit_id"], "page": unit["page"],
                        "block_id": unit["block_ids"][0],
                        "char_start": abs_start, "char_end": abs_end,
                    })
                    continue
                subj_head = head_noun(parsed["subject"])
                if not parsed["object"].strip() and parsed["relation"] not in REPORTING:
                    fragments.append({
                        "text": quote, "reason": "empty_complement",
                        "unit_id": unit["unit_id"], "page": unit["page"],
                        "block_id": unit["block_ids"][0],
                        "char_start": abs_start, "char_end": abs_end,
                    })
                    continue
                if _is_meta_statement(parsed, subj_head):
                    fragments.append({
                        "text": quote, "reason": "meta_statement",
                        "unit_id": unit["unit_id"], "page": unit["page"],
                        "block_id": unit["block_ids"][0],
                        "char_start": abs_start, "char_end": abs_end,
                    })
                    continue
                inherited = None
                if not parsed["subject"].strip():
                    inherited = prev_id
                    if prev_id:
                        prev = next(c for c in claims if c["assertion_id"] == prev_id)
                        parsed["subject"] = prev["assertion"]["subject"]["label"]
                        parsed["subject_inherited_from"] = prev_id
                n_claim = len(claims) + 1
                claim = {
                    "assertion_id": f"a-{n_claim:04d}",
                    "assertion": {
                        "text": quote,
                        "subject": {"label": parsed["subject"],
                                    "surface": parsed["subject"],
                                    "head": head_noun(parsed["subject"]),
                                    "type": noun_type(parsed["subject"])},
                        "relation": {"id": parsed["relation"],
                                     "surface": parsed["verb"]["surface"],
                                     "verified": not parsed.get("unverified", False),
                                     "family": parsed["family"],
                                     "polarity": "negative" if parsed["negated"] else "positive"},
                        "object": {"label": parsed["object"],
                                   "surface": parsed["object"],
                                   "head": head_noun(parsed["object"]),
                                   "type": noun_type(parsed["object"])},
                        "agent": parsed["agent"] or None,
                        "passive_voice": parsed["passive"],
                        "conditions": parsed["conditions"],
                        "quantities": parsed["quantities"],
                        "certainty": {"level": parsed["certainty"],
                                      "cues": parsed["certainty_cues"]},
                        "negated": parsed["negated"],
                        "claim_type": parsed["claim_type"],
                        "discourse_markers": cues,
                        "citations": cites,
                        "verb_verified": not parsed.get("unverified", False),
                    },
                    "evidence": {
                        "kind": "caption" if unit["kind"] in ("caption", "figure_note") else "text",
                        "quote": quote,
                        "support": "direct",
                        "locator": {
                            "page": unit["page"],
                            "block_id": unit["block_ids"][0],
                            "block_ids": unit["block_ids"],
                            "bbox": unit["bbox"],
                            "section": unit.get("section"),
                            "unit_id": unit["unit_id"],
                            "char_start": abs_start,
                            "char_end": abs_end,
                        },
                        "sufficiency": {"covers_subject": True, "covers_object": True,
                                        "covers_quantity": True, "score": 1.0},
                        "antecedent": None,
                    },
                    "provenance": {},
                    "quality": {"issues": [], "needs_review": False},
                }
                claims.append(claim)
                prev_id = claim["assertion_id"]
                claim["_unit"] = unit["unit_id"]
                claim["_seq"] = n_claim
                if max_claims and len(claims) >= max_claims:
                    return claims, fragments
        last_in_unit[unit["unit_id"]] = prev_id
    _resolve_antecedents(claims)
    _bind_cross_refs(claims, source)
    return claims, fragments


# --------------------------------------------------------------------------- #
# evidence completeness
# --------------------------------------------------------------------------- #

def _sufficiency(claim: dict) -> dict:
    quote = claim["evidence"]["quote"]
    q_tokens = set(content_tokens(quote))
    subj = claim["assertion"]["subject"]["head"]
    obj = claim["assertion"]["object"]["head"]
    inherited = claim["evidence"]["antecedent"] is not None
    checks = {
        "covers_subject": inherited or (bool(subj) and subj in q_tokens),
        "covers_object": (not obj) or obj in q_tokens,
        "covers_quantity": all(
            q["raw"].split()[0].lower() in norm_key(quote) for q in claim["assertion"]["quantities"]
        ),
        "enough_content": len(content_tokens(quote)) >= 4,
    }
    applicable = [v for k, v in checks.items() if k != "enough_content"]
    score = sum(1 for v in applicable if v) / max(1, len(applicable))
    if not checks["enough_content"]:
        score = min(score, 0.5)
    checks["score"] = round(score, 3)
    return checks


def _resolve_antecedents(claims: list[dict]) -> None:
    by_id = {c["assertion_id"]: c for c in claims}
    for c in claims:
        src = c["assertion"].pop("subject_inherited_from", None)
        if not src or src not in by_id:
            continue
        ant = by_id[src]
        c["evidence"]["antecedent"] = {
            "assertion_id": ant["assertion_id"],
            "subject": ant["assertion"]["subject"]["label"],
            "quote": ant["evidence"]["quote"],
            "locator": ant["evidence"]["locator"],
        }
        c["evidence"]["support"] = "indirect"


def _bind_cross_refs(claims: list[dict], source: dict, parsed: dict | None = None) -> None:
    captions: dict[str, dict] = {}
    if parsed:
        for b in parsed.get("blocks", []):
            if b.get("type") != "caption":
                continue
            m = CROSSREF_RE.search(b["text"][:80])
            if m:
                key = norm_key(m.group(1) + " " + m.group(2))
                captions.setdefault(key, {"block_id": b["id"], "page": b["page"],
                                          "bbox": b.get("bbox"), "text": b["text"][:400]})
    for c in claims:
        refs = []
        for m in CROSSREF_RE.finditer(c["assertion"]["text"]):
            label = m.group(0).strip()
            key = norm_key(m.group(1) + " " + m.group(2))
            refs.append({"label": label, "kind": "figure" if m.group(1).lower().startswith("fig") else "table",
                         "caption_block": captions.get(key, {}).get("block_id"),
                         "caption_text": captions.get(key, {}).get("text")})
        if refs:
            c["evidence"]["cross_refs"] = refs
            if c["evidence"]["support"] == "direct":
                c["evidence"]["support"] = "indirect"
        su = _sufficiency(c)
        c["evidence"]["sufficiency"] = su
        if not su["covers_subject"] and c["evidence"]["antecedent"] is None:
            c["evidence"]["sufficiency"]["score"] = min(su["score"], 0.6)


# --------------------------------------------------------------------------- #
# quality rules
# --------------------------------------------------------------------------- #

RULES = {
    "NP001": ("claim_overpacked", "P1", "单条断言仍含两个以上谓词，应继续拆分"),
    "NP002": ("subject_unresolved", "P1", "主体为代词且无同单元先行词，无法确定断言指向"),
    "NP003": ("subject_generic", "P2", "主体为泛指名词（this/studies/results），指代对象需回填"),
    "NP004": ("claim_too_broad", "P2", "因果或定量断言缺少条件限定，或使用绝对量词，覆盖面过宽"),
    "NP005": ("evidence_insufficient", "P1", "证据片段不足以支撑断言（缺少主体/宾语/数值）"),
    "NP006": ("numeric_unsupported", "P2", "断言数值未出现在证据片段中"),
    "NP007": ("numeric_conflict", "P2", "同一主体同一量纲在不同位置出现不同数值，需人工裁定"),
    "NP008": ("relation_overclaim", "P1", "证据为相关性/推测性表述，关系被写成因果或确定性断言"),
    "NP009": ("provenance_missing", "P2", "来源元数据缺失（DOI/年份/期刊），无法回溯"),
    "NP010": ("citation_only_support", "P2", "断言仅由引用支撑，本文未提供直接证据"),
    "NP011": ("cross_ref_evidence", "P3", "断言引用了图表编号，证据位于图表而非正文"),
    "NP012": ("duplicate_claim", "P3", "与已有断言重复，已合并"),
    "NP013": ("predicate_unverified", "P2", "谓词不在受控词表中，关系类型为待核的 related_to"),
}


def _issue(rule_id: str, detail: str, evidence: dict | None = None) -> dict:
    name, sev, desc = RULES[rule_id]
    return {"rule_id": rule_id, "name": name, "severity": sev,
            "message": desc, "detail": detail, "evidence": evidence or {},
            "action": "回原文复核该条断言后决定修正或降级" if sev != "P3" else "无需处置，仅记录"}


def qc_claim(claim: dict, prov: dict, rules_on: set[str] | None = None) -> list[dict]:
    a, ev = claim["assertion"], claim["evidence"]
    on = rules_on or set(RULES)
    out: list[dict] = []

    if "NP001" in on:
        obj_label = a["object"]["label"] or ""
        if obj_label:
            parts = re.split(r"\b(?:and|but|whereas|while|yet)\b|;", obj_label)
            for part in parts[1:]:
                if _has_finite_verb(part) and len(content_tokens(part)) >= 3:
                    out.append(_issue("NP001", f"宾语部分含第二个谓词：{part.strip()[:60]}",
                                      {"object_tail": part.strip()[:160]}))
                    break

    if "NP002" in on and a["subject"]["head"] in PRONOUN_SUBJECTS:
        if ev.get("antecedent") is None:
            out.append(_issue("NP002", f"主体为代词 {a['subject']['label']!r}，前文无可用先行词",
                              {"subject": a["subject"]["label"]}))

    if "NP003" in on and a["subject"]["head"] in GENERIC_SUBJECTS:
        if ev.get("antecedent") is None:
            out.append(_issue("NP003", f"主体 {a['subject']['label']!r} 为泛指",
                              {"subject": a["subject"]["label"]}))

    if "NP004" in on:
        low = a["text"].lower()
        abs_hit = [w for w in ABSOLUTE_QUANT if w in low]
        if a["relation"]["family"] in ("causal", "change") and not a["conditions"] and abs_hit:
            out.append(_issue("NP004", f"绝对量词 {abs_hit} 且无条件限定",
                              {"quantifiers": abs_hit}))

    if "NP005" in on:
        su = ev["sufficiency"]
        if su["score"] < 1.0:
            missing = [k for k, v in su.items() if isinstance(v, bool) and not v]
            out.append(_issue("NP005", f"缺失项 {missing}，证据完整度 {su['score']}",
                              {"sufficiency": su}))

    if "NP006" in on:
        q = norm_key(ev["quote"])
        for item in a["quantities"]:
            if item["raw"].split()[0].lower() not in q:
                out.append(_issue("NP006", f"数值 {item['raw']} 不在证据片段内",
                                  {"quantity": item["raw"]}))

    if "NP008" in on:
        cue_set = set(a["certainty"]["cues"])
        hedge_only = cue_set and not cue_set & set(ASSERTIVE_CUES)
        assoc_verb = re.search(r"\b(associated with|correlated with|related to|linked to)\b",
                               ev["quote"], re.IGNORECASE)
        if assoc_verb and a["relation"]["family"] in ("causal", "change"):
            out.append(_issue("NP008", "证据为相关性表述，关系类型被判为因果/变化",
                              {"cue": assoc_verb.group(0), "relation": a["relation"]["id"]}))
        elif hedge_only and a["certainty"]["level"] == "asserted":
            out.append(_issue("NP008", "证据含推测线索但断言被标为确定",
                              {"cues": sorted(cue_set)}))

    if "NP009" in on:
        missing = [k for k in ("doi", "year", "venue") if not prov.get(k)]
        if missing:
            out.append(_issue("NP009", f"缺失字段 {missing}", {"missing": missing}))

    if "NP010" in on and a["citations"] and len(content_tokens(ev["quote"])) <= 8:
        out.append(_issue("NP010", f"证据仅 {len(content_tokens(ev['quote']))} 个实词并附引用",
                          {"citations": a["citations"]}))

    if "NP013" in on and not a.get("verb_verified", True):
        out.append(_issue("NP013", f"谓词 {a['relation']['surface']!r} 未在受控词表中匹配",
                          {"surface": a["relation"]["surface"]}))

    if "NP011" in on and ev.get("cross_refs"):
        out.append(_issue("NP011", "证据涉及图表：" + ", ".join(r["label"] for r in ev["cross_refs"]),
                          {"cross_refs": ev["cross_refs"]}))
    return out


def qc_numeric_conflicts(claims: list[dict]) -> dict[str, list[dict]]:
    groups: dict[tuple, list[dict]] = {}
    for c in claims:
        for q in c["assertion"]["quantities"]:
            if q["value"] is None or not q["unit"]:
                continue
            key = (c["assertion"]["subject"]["head"], q["unit"].lower())
            groups.setdefault(key, []).append({"claim": c["assertion_id"],
                                               "value": q["value"], "raw": q["raw"],
                                               "unit": q["unit"],
                                               "unit_id": c["evidence"]["locator"]["unit_id"]})
    found: dict[str, list[dict]] = {}
    for key, items in groups.items():
        vals = {round(i["value"], 4) for i in items}
        units = {i["unit_id"] for i in items}
        if len(vals) > 1 and len(units) > 1:
            for i in items:
                found.setdefault(i["claim"], []).append(
                    _issue("NP007", f"主体 {key[0]!r} 的 {key[1]} 值出现 {sorted(vals)}",
                           {"values": sorted(vals), "peers": [x["claim"] for x in items]}))
    return found


def dedupe_claims(claims: list[dict]) -> tuple[list[dict], int]:
    seen: dict[str, str] = {}
    kept: list[dict] = []
    merged = 0
    for c in claims:
        a = c["assertion"]
        key = "|".join([norm_key(a["subject"]["head"]), a["relation"]["id"],
                        norm_key(a["object"]["head"]), a["relation"]["polarity"]])
        if key in seen and content_tokens(a["text"]):
            merged += 1
            c["quality"]["issues"].append(
                _issue("NP012", f"与 {seen[key]} 重复", {"same_as": seen[key]}))
            c["duplicate_of"] = seen[key]
            continue
        seen[key] = c["assertion_id"]
        kept.append(c)
    return kept, merged


def mint_id(prov: dict, claim: dict) -> str:
    payload = "|".join([
        prov.get("source_sha256", ""),
        claim["assertion"]["subject"]["head"],
        claim["assertion"]["relation"]["id"],
        claim["assertion"]["object"]["head"],
        claim["assertion"]["relation"]["polarity"],
        claim["evidence"]["quote"][:200],
        str(claim["evidence"]["locator"]["page"]),
    ])
    return "np-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def locator_uri(prov: dict, loc: dict) -> str:
    return (f"paper://{prov.get('source_sha256', 'unknown')[:16]}"
            f"#page={loc.get('page')}&block={loc.get('block_id')}"
            f"&chars={loc.get('char_start')}-{loc.get('char_end')}")


# --------------------------------------------------------------------------- #
# question answering over bound claims
# --------------------------------------------------------------------------- #

def answer_questions(claims: list[dict], questions: list[str], top_k: int = 4) -> list[dict]:
    answers = []
    for q in questions:
        q_tokens = set(content_tokens(q))
        scored = []
        for c in claims:
            hay = set(content_tokens(c["assertion"]["text"] + " " + c["assertion"]["subject"]["label"]))
            overlap = len(q_tokens & hay) / max(1, len(q_tokens))
            if overlap <= 0:
                continue
            scored.append((overlap, c))
        scored.sort(key=lambda x: (-x[0], x[1]["assertion_id"]))
        picks = scored[:top_k]
        if not picks or picks[0][0] < 0.25:
            answers.append({
                "question": q, "status": "cannot_determine",
                "answer": "材料中未找到可直接支撑该问题的断言，需要人工判断或补充材料",
                "assertion_ids": [], "confidence": 0.0,
            })
            continue
        answers.append({
            "question": q,
            "status": "answered",
            "answer": "；".join(p[1]["assertion"]["text"] for p in picks[:2]),
            "assertion_ids": [p[1]["assertion_id"] for p in picks],
            "evidence": [{"assertion_id": p[1]["assertion_id"],
                          "quote": p[1]["evidence"]["quote"],
                          "locator": p[1]["evidence"]["locator"]} for p in picks],
            "confidence": round(picks[0][0], 3),
        })
    return answers
