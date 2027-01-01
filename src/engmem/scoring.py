"""Deterministic search ranking: spine-field matching plus BM25 over body sections."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field, replace

from engmem import cache, section_index, sensitive
from engmem.inflections import WordForms
from engmem.section_index import SectionEntry
from engmem.sections import (
    CANONICAL_ROLES,
    Section,
    role_is_inherited,
    sections_for_role,
    split_sections,
)
from engmem.spine import UNCONFIRMED, Doc, linked_repos
from engmem.tokens import (
    camel_expansion,
    contains_literal,
    is_restricted,
    normalize_token,
    tokenize_raw,
    underscore_names,
)
from engmem.versions import split_reference

FIELD_WEIGHTS = {"id": 5, "entities": 3, "title": 2, "tags": 1}

# statuses that never appear as a primary result (data-model.md "State transitions")
_NEVER_PRIMARY = frozenset({"draft", "superseded", UNCONFIRMED})

# see contracts/scoring.md — a lone slug word is as informative as a title word
ID_SLUG_WEIGHT = FIELD_WEIGHTS["title"]

# BM25 over section bodies; k1/b tuned for this corpus's section-length
# distribution — see contracts/scoring.md
BM25_K1 = 1.2
BM25_B = 0.6
DF_CEILING_RATIO = 0.5
PHRASE_BONUS = 0.25
# a hit matching fewer distinct query words than this, and no identifier, is a weak candidate;
# a shorter query needs all its words. A count, not a calibrated threshold — contracts/scoring.md
MIN_COVERED_WORDS = 2
# a matched word this short (characters, after normalisation) counts toward MIN_COVERED_WORDS only
# as an identifier: `for`, `и`, `και`, `der` are what two-word coverage was cleared with (US-14)
SHORT_WORD_MAX_CHARS = 3


def _field_token_sets(value) -> tuple[frozenset[str], frozenset[str]]:
    """`(original_tokens, all_tokens_including_derived_fragments)`."""
    originals: set[str] = set()
    all_tokens: set[str] = set()
    items = value if isinstance(value, list) else [value]

    for item in items:
        for raw in tokenize_raw(str(item)):
            orig = normalize_token(raw)
            originals.add(orig)
            all_tokens.add(orig)
            expansion = camel_expansion(raw)
            if expansion:
                parts_norm, acronym = expansion
                all_tokens.update(parts_norm)
                all_tokens.add(acronym)

    return frozenset(originals), frozenset(all_tokens)


_KEPT_FIELDS: cache.KeptByPath[dict[str, tuple[frozenset[str], frozenset[str]]]] = (
    cache.KeptByPath()
)


def _doc_field_index(doc: Doc) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    fields = {"id": doc.id, "entities": doc.entities, "title": doc.title, "tags": doc.tags}
    return _KEPT_FIELDS.get(
        doc.path, fields, lambda: {name: _field_token_sets(value) for name, value in fields.items()}
    )


@dataclass
class _QueryToken:
    text: str
    restricted: bool  # True: may only match ORIGINAL (unsplit) field/section tokens


@dataclass(frozen=True)
class _QueryWord:
    """One word as typed, with the tokens it searches for: itself, then any CamelCase parts."""

    original: str
    tokens: tuple[str, ...]
    camel: bool


@dataclass(frozen=True)
class _CompoundName:
    """`WidgetCache` or `widget_cache` as typed: the query words it spans, its parts, and both
    spellings (contracts/scoring.md, "Compound names")."""

    words: tuple[str, ...]
    parts: tuple[str, ...]

    @property
    def joined(self) -> str:
        return "".join(self.parts)

    @property
    def snake(self) -> str:
        return "_".join(self.parts)

    def whole_in(self, text: str) -> bool:
        return contains_literal(text, self.joined) or contains_literal(text, self.snake)

    def side_by_side_in(self, text: str) -> bool:
        words = " ".join(text.replace("-", " ").split())
        return contains_literal(words, " ".join(self.parts))

    def literal_tokens(self, entry: SectionEntry, body: str) -> set[str]:
        """The query tokens this section's own spelling of the name vouches for."""
        if self.joined in entry.literal_tf and contains_literal(body, self.joined):
            return {self.joined, *self.parts}
        if contains_literal(body, self.snake):
            return set(self.parts)
        return set()


def _compound_names(query: str) -> list[_CompoundName]:
    names: dict[tuple[str, ...], _CompoundName] = {}
    for raw in tokenize_raw(query):
        word = normalize_token(raw)
        expansion = None if is_restricted(word) else camel_expansion(raw)
        if expansion:
            names[(word,)] = _CompoundName((word,), tuple(expansion[0]))
    for tokens in underscore_names(query):
        words = tuple(map(normalize_token, tokens))
        names[words] = _CompoundName(words, words)
    return list(names.values())


def _build_query_words(query: str) -> list[_QueryWord]:
    """Distinct query words in first-seen order, the same tokens `_build_query_tokens` searches
    for grouped by the word that produced them (contracts/scoring.md, "Weak candidates")."""
    tokens: dict[str, list[str]] = {}
    camel: set[str] = set()
    for raw in tokenize_raw(query):
        orig = normalize_token(raw)
        word_tokens = tokens.setdefault(orig, [orig])
        expansion = None if is_restricted(orig) else camel_expansion(raw)
        if expansion is None:
            continue
        # `responsecache` then `ResponseCache` is one word; the second spelling adds its parts
        camel.add(orig)
        parts_norm, acronym = expansion
        word_tokens += [t for t in (*parts_norm, acronym) if t not in word_tokens]
    return [_QueryWord(orig, tuple(ts), orig in camel) for orig, ts in tokens.items()]


def _build_query_tokens(query: str) -> list[_QueryToken]:
    """Distinct query tokens in first-seen order, each carrying its own restricted-ness."""
    # see contracts/scoring.md, "One rule per query token"
    tokens: dict[str, _QueryToken] = {}

    def add(text: str) -> None:
        if text not in tokens:
            tokens[text] = _QueryToken(text, is_restricted(text))

    for raw in tokenize_raw(query):
        orig = normalize_token(raw)
        add(orig)
        if is_restricted(orig):
            continue

        expansion = camel_expansion(raw)
        if expansion:
            parts_norm, acronym = expansion
            for p in parts_norm:
                add(p)
            add(acronym)
    return list(tokens.values())


@dataclass(frozen=True)
class Strength:
    """Whether a hit is only a weak candidate, and the words that say why (contracts/scoring.md,
    "Weak candidates"). A verdict on the match, never a probability of usefulness."""

    weak: bool
    covered: tuple[str, ...]  # the query words the hit matched, in query order
    n_words: int  # distinct words in the query
    # the covered words that count toward MIN_COVERED_WORDS; a short word only as an identifier
    counted: tuple[str, ...] = ()
    word_forms: str | None = None
    # compound names the hit matched only by a part, the acronym, or parts standing apart
    partial: tuple[str, ...] = ()


@dataclass
class SectionHit:
    section: Section
    score: float
    matched_tokens: list[str]


@dataclass
class Hit:
    doc: Doc
    score: float
    matched_fields: dict[str, list[str]] = field(default_factory=dict)
    ambiguous: bool = False
    # every matched section, best first; matched_fields only names the winner
    # (see _search_core) — this is the fuller list the renderer walks
    section_hits: list[SectionHit] = field(default_factory=list)
    strength: Strength = field(default_factory=lambda: Strength(False, (), 0))
    # the query is this record's whole id, or that of a record it replaced
    named: bool = False

    @property
    def weak(self) -> bool:
        return self.strength.weak


@dataclass
class SupersededNote:
    doc: Doc
    successor: Doc | None
    score: float
    strength: Strength = field(default_factory=lambda: Strength(False, (), 0))
    # the chain past `successor` (contracts/output.md, "A redirect follows the chain")
    onward: tuple[Doc, ...] = ()
    loops: bool = False
    named: bool = False  # the query is this record's whole id

    @property
    def weak(self) -> bool:
        return self.strength.weak


@dataclass
class SearchOutcome:
    hits: list[Hit]
    ambiguous: bool
    superseded_notes: list[SupersededNote]
    # the published corpus's section entries, so the draft pass does not load them again
    entries: list[SectionEntry] = field(default_factory=list, repr=False, compare=False)
    n_searched: int = field(default=0, repr=False, compare=False)
    strict_scope: Scope | None = None


def _id_field_weight(
    qt: _QueryToken,
    id_originals: frozenset[str],
    id_all: frozenset[str],
    whole_id_matched: bool,
) -> int | None:
    candidates = id_originals if qt.restricted else id_all
    if qt.text not in candidates:
        return None
    # a numeric ticket component is unambiguous alone; a slug word only earns
    # full id weight when the query named the whole id
    if qt.text.isdigit() or whole_id_matched:
        return FIELD_WEIGHTS["id"]
    return ID_SLUG_WEIGHT


def _entity_token_sets(doc: Doc) -> list[set[str]]:
    """Each entity's own original tokens: `brand policy` is one entity of two words."""
    items = doc.entities if isinstance(doc.entities, list) else [doc.entities]
    return [{normalize_token(raw) for raw in tokenize_raw(str(item))} for item in items]


def _names_identifier(
    word: _QueryWord, doc: Doc, entities: list[set[str]], matched: set[str]
) -> bool:
    """The word is the record's whole id or ticket number, an entity matched in full, or a
    CamelCase name it carries whole — never a slug word, nor part of a longer name."""
    id_originals = _doc_field_index(doc)["id"][0]
    if word.original in id_originals and (
        word.original.isdigit() or id_originals.issubset(matched)
    ):
        return True
    if any(word.original in tokens and tokens <= matched for tokens in entities):
        return True
    return word.camel and word.original in matched


def _is_short(word: _QueryWord) -> bool:
    return len(word.original) <= SHORT_WORD_MAX_CHARS


def _name_texts(doc: Doc, section_hits: list[SectionHit]) -> list[str]:
    fields = [doc.id, doc.title, *doc.entities, *doc.tags]
    sections = [text for hit in section_hits for text in (hit.section.heading, hit.section.body)]
    return [normalize_token(text) for text in fields + sections]


def _strength(
    words: list[_QueryWord], names: list[_CompoundName], doc: Doc, matched: set[str],
    section_hits: list[SectionHit],
) -> Strength:
    covered = tuple(w.original for w in words if not matched.isdisjoint(w.tokens))
    entities = _entity_token_sets(doc)
    if any(_names_identifier(w, doc, entities, matched) for w in words if w.original in covered):
        return Strength(False, covered, len(words), covered)
    # the text decides, not the tokens: a short part (`db` of `DbPool`) never matches a fragment
    touched = [name for name in names if not set(covered).isdisjoint(name.words)]
    texts = _name_texts(doc, section_hits) if touched else []
    if any(name.whole_in(text) for name in touched for text in texts):
        return Strength(False, covered, len(words), covered)
    partial = [name for name in touched if not any(map(name.side_by_side_in, texts))]
    in_part = {word for name in partial for word in name.words}
    counted = tuple(
        w.original for w in words
        if w.original in covered and not _is_short(w) and w.original not in in_part
    )
    # a query of short words alone still needs one counted word, so it never passes on none
    countable = sum(1 for w in words if not _is_short(w))
    needed = max(1, min(MIN_COVERED_WORDS, countable))
    return Strength(
        len(counted) < needed, covered, len(words), counted,
        partial=tuple("_".join(name.words) for name in partial),
    )


def _spine_score(query_tokens: list[_QueryToken], doc: Doc) -> tuple[float, dict[str, list[str]]]:
    """Scores `doc` against `query_tokens` on the four spine fields only."""
    if not query_tokens:
        return 0.0, {}

    field_index = _doc_field_index(doc)
    id_originals, id_all = field_index["id"]
    query_texts = {qt.text for qt in query_tokens}
    whole_id_matched = bool(id_originals) and id_originals.issubset(query_texts)

    matched_count = 0
    total_weight = 0.0
    matched_fields: dict[str, list[str]] = {}

    for qt in query_tokens:
        best_weight = 0
        best_field = None
        for field_name, weight in FIELD_WEIGHTS.items():
            if field_name == "id":
                w = _id_field_weight(qt, id_originals, id_all, whole_id_matched)
                if w is None:
                    continue
            else:
                originals, all_tokens = field_index[field_name]
                candidates = originals if qt.restricted else all_tokens
                if qt.text not in candidates:
                    continue
                w = weight
            if w > best_weight:
                best_weight = w
                best_field = field_name

        if best_field is not None:
            matched_count += 1
            total_weight += best_weight
            matched_fields.setdefault(best_field, []).append(qt.text)

    if matched_count == 0:
        return 0.0, {}

    score = total_weight * (matched_count / len(query_tokens))
    return score, matched_fields


def _build_section_index(docs: list[Doc], store_docs: list[Doc]) -> list[SectionEntry]:
    """`section_index.build_section_index`, the one store-wide entry point: it also forgets the
    spine field indexes of documents no longer in the store, before anything is built."""
    _KEPT_FIELDS.retain(doc.path for doc in store_docs)
    return section_index.build_section_index(docs, store_docs)


def _document_frequencies(
    entries: list[SectionEntry], query_tokens: list[_QueryToken]
) -> tuple[Counter[str], Counter[str]]:
    """Entries holding each query token: the only frequencies `_bm25_entry_score` reads."""
    texts = {qt.text for qt in query_tokens}
    df_literal = Counter(t for entry in entries for t in texts if t in entry.literal_tf)
    df_derived = Counter(t for entry in entries for t in texts if t in entry.derived_tf)
    return df_literal, df_derived


def _single_document_terms(entries: list[SectionEntry], terms: set[str]) -> set[str]:
    owners: dict[str, str] = {}
    remaining = terms.copy()
    for entry in entries:
        if not remaining:
            break
        candidates = {
            term for term in remaining
            if term in entry.literal_tf and owners.get(term) != entry.doc_id
        }
        if not candidates:
            continue
        body = normalize_token(entry.section.body)
        for term in candidates:
            if not contains_literal(body, term):
                continue
            if term in owners:
                remaining.remove(term)
            else:
                owners[term] = entry.doc_id
    return owners.keys() & remaining


@dataclass(frozen=True)
class _LiteralQuery:
    originals: set[str]
    phrase: str
    unique: set[str]
    names: list[_CompoundName]

    def match(self, entry: SectionEntry) -> tuple[set[str], bool]:
        literal = entry.literal_tf.keys()
        candidate = bool(self.phrase) and self.originals <= literal
        terms = self.unique & literal if self.unique else set()
        names = [n for n in self.names if n.joined in literal or literal >= set(n.parts)]
        if not candidate and not terms and not names:
            return terms, False
        body = " ".join(normalize_token(entry.section.body).split())
        exact = candidate and contains_literal(body, self.phrase)
        allowed = set(self.originals) if exact else {w for w in terms if contains_literal(body, w)}
        for name in names:
            allowed |= name.literal_tokens(entry, body)
        return allowed, exact


def _bm25_entry_score(
    query_tokens: list[_QueryToken],
    entry: SectionEntry,
    df_literal: Counter[str],
    df_derived: Counter[str],
    n: int,
    avgdl: float,
    literal: _LiteralQuery,
) -> tuple[float, list[str]]:
    allowed, exact = literal.match(entry)
    score = PHRASE_BONUS if exact else 0.0
    matched: list[str] = []
    for qt in query_tokens:
        # restricted tokens may only match literal text, never a CamelCase
        # fragment, or e.g. "MQ" would match any word starting with those letters
        tf_map = entry.literal_tf if qt.restricted else entry.derived_tf
        tf = tf_map.get(qt.text, 0)
        if tf == 0:
            continue
        df_map = df_literal if qt.restricted else df_derived
        # df >= 1 whenever tf > 0: this entry contributed the key to the counter
        df = df_map[qt.text]
        if df / n > DF_CEILING_RATIO:
            if qt.text not in allowed:
                continue
            # a part of a CamelCase name has no literal count of its own
            if literal_tf := entry.literal_tf[qt.text]:
                df, tf = df_literal[qt.text], literal_tf
        idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
        denom = tf + BM25_K1 * (1 - BM25_B + BM25_B * entry.length / avgdl)
        score += idf * tf * (BM25_K1 + 1) / denom
        matched.append(qt.text)
    return score, matched


def _body_scores_from_entries(
    entries: list[SectionEntry], query_tokens: list[_QueryToken], query: str, originals: set[str],
    names: list[_CompoundName],
) -> dict[str, tuple[float, list[SectionHit]]]:
    """A document scores its single best section, not the sum — else it wins by section count."""
    if not query_tokens:
        return {}

    n = len(entries)
    if n == 0:
        return {}
    avgdl = sum(e.length for e in entries) / n
    if avgdl == 0:
        return {}
    df_literal, df_derived = _document_frequencies(entries, query_tokens)

    phrase = " ".join(normalize_token(query).split()) if len(originals) >= 2 else ""
    common = {
        qt.text for qt in query_tokens
        if (df_literal if qt.restricted else df_derived)[qt.text] / n > DF_CEILING_RATIO
    }
    frequent = common & originals
    unique = _single_document_terms(entries, frequent) if frequent else set()
    lost = [name for name in names if not common.isdisjoint((*name.words, *name.parts))]
    literal = _LiteralQuery(originals, phrase, unique, lost)

    by_doc: dict[str, list[SectionHit]] = {}
    for entry in entries:
        score, matched = _bm25_entry_score(
            query_tokens, entry, df_literal, df_derived, n, avgdl, literal
        )
        if score <= 0:
            continue
        by_doc.setdefault(entry.doc_id, []).append(
            SectionHit(section=entry.section, score=score, matched_tokens=matched)
        )

    result: dict[str, tuple[float, list[SectionHit]]] = {}
    for doc_id, hits in by_doc.items():
        hits.sort(key=lambda h: -h.score)
        result[doc_id] = (hits[0].score, hits)
    return result


def _cluster_key_for_short_token(token: str, doc: Doc) -> str | None:
    """The longer entity whose CamelCase acronym equals `token`, as this doc's cluster key."""
    for entity in doc.entities:
        for raw in tokenize_raw(entity):
            expansion = camel_expansion(raw)
            if expansion is None:
                continue
            _, acronym = expansion
            if acronym == token:
                return normalize_token(raw)
    return None


@dataclass(frozen=True)
class Scope:
    """Chosen repositories, the records linked to none, or every record with its links shown
    (US-09, US-10); exactly one of the three."""

    repos: tuple[str, ...] = ()
    unscoped: bool = False
    all_repos: bool = False
    strict_repo: bool = False
    # derived from `repos`, so it stays out of `==`, the hash and the repr (contracts/scoring.md)
    repo_keys: frozenset[str] = field(init=False, repr=False, compare=False)
    repo_finding: sensitive.Finding | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if isinstance(self.repos, str):
            raise TypeError("repos is a tuple of repository names, not one name")
        names = tuple(name.strip() for name in self.repos)
        if not isinstance(self.strict_repo, bool):
            raise TypeError("strict_repo must be a boolean")
        if self.strict_repo and not names:
            raise ValueError("strict_repo requires a named repository")
        if not all(names):
            raise ValueError("a repository scope needs a name")
        if (bool(names), self.unscoped, self.all_repos).count(True) != 1:
            raise ValueError(
                "a scope is repositories, the unscoped records or all repositories, exactly one"
            )
        object.__setattr__(self, "repo_finding", _check_repos(names))
        object.__setattr__(self, "repos", _distinct_repos(names))
        object.__setattr__(self, "repo_keys", frozenset(repo_key(name) for name in self.repos))


def repo_key(name: str) -> str:
    """What two repository names are compared by: case and surrounding space do not count."""
    return name.strip().casefold()


def _check_repos(names: tuple[str, ...]) -> sensitive.Finding | None:
    for name in names:
        if finding := sensitive.check(repo=name):
            return finding
    return None


def _distinct_repos(names: tuple[str, ...]) -> tuple[str, ...]:
    """One name per `repo_key`, in the order given, spelled as first given."""
    by_key: dict[str, str] = {}
    for name in names:
        by_key.setdefault(repo_key(name), name)
    return tuple(by_key.values())


def in_scope(doc: Doc, scope: Scope) -> bool:
    """Only the explicit `repos` link decides; title and tags never stand in for it."""
    if scope.all_repos:
        return True
    keys = {repo_key(name) for name in linked_repos(doc)}
    if scope.unscoped:
        return not keys
    return not keys.isdisjoint(scope.repo_keys)


def link_documents(docs: list[Doc], scope: Scope | None) -> list[Doc]:
    if scope is None or not scope.strict_repo:
        return docs
    return [doc for doc in docs if in_scope(doc, scope)]


def ranking_corpus(docs: list[Doc], scope: Scope | None = None) -> list[Doc]:
    """The documents a search ranks over: no draft, no record of unconfirmed status, and only the
    scope's records when one is chosen (contracts/scoring.md)."""
    return [
        doc for doc in docs
        if doc.status not in ("draft", UNCONFIRMED) and (scope is None or in_scope(doc, scope))
    ]


def search(
    docs: list[Doc], query: str, scope: Scope | None = None, *, exact: bool = False
) -> SearchOutcome:
    corpus = ranking_corpus(docs, scope)
    entries = _build_section_index(corpus, docs)
    outcome = _search_core(corpus, link_documents(docs, scope), query, entries, exact=exact)
    outcome = _lead_with_named(outcome, query, corpus)
    outcome.strict_scope = scope if scope is not None and scope.strict_repo else None
    outcome.entries = entries
    outcome.n_searched = len(corpus)
    if exact or any(not found.weak for found in [*outcome.hits, *outcome.superseded_notes]):
        return outcome
    forms = WordForms.for_query(query)
    if forms:
        # the whole phrase in another form says more than one shared word, so it goes first
        phrases = _word_form_hits(corpus, entries, forms)
        found = {hit.doc.id for hit in phrases}
        outcome.hits = phrases + [hit for hit in outcome.hits if hit.doc.id not in found]
    return outcome


def _confirmed_end(note: SupersededNote) -> Doc | None:
    """The active record a redirect ends at, when no link of the chain is contradicted."""
    if note.successor is None or note.loops:
        return None
    chain = [note.doc, note.successor, *note.onward]
    for prior, later in zip(chain, chain[1:]):
        if later.supersedes and split_reference(later.supersedes)[0] != prior.id:
            return None
    end = chain[-1]
    return end if end.status == "active" and end.body.strip() else None


def _lead_with_named(outcome: SearchOutcome, query: str, corpus: list[Doc]) -> SearchOutcome:
    """Puts the record whose whole id is the query first, or the confirmed current record that
    replaced it (contracts/scoring.md, "A whole id leads")."""
    wanted = normalize_token(query.strip())
    if [normalize_token(doc.id) for doc in corpus].count(wanted) != 1:
        return outcome
    named = next((h for h in outcome.hits if normalize_token(h.doc.id) == wanted), None)
    if named is None:
        note = next(
            (n for n in outcome.superseded_notes if normalize_token(n.doc.id) == wanted), None
        )
        if note is None:
            return outcome
        note.named = True
        current = _confirmed_end(note)
        if current is None or not any(doc is current for doc in corpus):
            return outcome
        named = next((h for h in outcome.hits if h.doc is current), None) or Hit(
            current, note.score, {"replaces": [note.doc.id]}
        )
    named.named = True
    named.strength = replace(named.strength, weak=False)
    outcome.hits = [named, *(hit for hit in outcome.hits if hit is not named)]
    return outcome


def _word_form_hits(
    corpus: list[Doc], entries: list[SectionEntry], forms: WordForms
) -> list[Hit]:
    by_doc: dict[str, list[SectionEntry]] = {}
    for entry in entries:
        if all(not group.isdisjoint(entry.literal_tf) for group in forms.alternatives):
            by_doc.setdefault(entry.doc_id, []).append(entry)

    hits = []
    for doc in corpus:
        if doc.status != "active":
            continue
        source = "title"
        filename_title = "title" in doc.degraded_fields and doc.title == doc.path.stem
        evidence = None if filename_title else forms.match(doc.title)
        sections = []
        if not evidence:
            source = "aliases"
            evidence = next(filter(None, map(forms.match, doc.aliases)), None)
        if not evidence:
            for entry in by_doc.get(doc.id, ()):
                section = entry.section
                evidence = forms.match(section.heading) or forms.match(section.body)
                if evidence:
                    source = section.locator
                    sections.append(SectionHit(section, 1.0, evidence.split()))
                    break
        if evidence:
            strength = Strength(True, (), len(set(forms.original)), word_forms=evidence)
            hits.append(Hit(doc, 1.0, {source: evidence.split()}, section_hits=sections, strength=strength))
    hits.sort(key=lambda hit: (-_date_ordinal(hit.doc), hit.doc.id))
    return hits


def _within_reach(doc: Doc, scope: Scope | None) -> bool:
    """In scope, or linking no repository yet when the search is not strict."""
    if scope is None or (not scope.strict_repo and not linked_repos(doc)):
        return True
    return in_scope(doc, scope)


def _draft_candidate(doc: Doc, scope: Scope | None, exclude: str | None) -> bool:
    """A draft with a Decision Log, in scope or linking no repository yet (contracts/scoring.md,
    "Drafts that also match")."""
    if doc.status != "draft" or doc.id == exclude or not _within_reach(doc, scope):
        return False
    return bool(sections_for_role(split_sections(doc.body), "decisions"))


def matching_drafts(
    docs: list[Doc],
    query: str,
    scope: Scope | None = None,
    exclude: str | None = None,
    published: SearchOutcome | None = None,
    *, exact: bool = False,
) -> list[Doc]:
    """Drafts a search would find, if published, among the published corpus; a pass of its own,
    so the published ranking and its statistics never see a draft (contracts/scoring.md)."""
    candidates = [doc for doc in docs if _draft_candidate(doc, scope, exclude)]
    if not candidates:
        return []
    published_corpus = ranking_corpus(docs, scope)
    corpus = published_corpus + candidates
    # the published pass already pruned the cache against the whole store
    if published is not None and published.entries:
        published_entries = published.entries
        if not {e.doc_id for e in published_entries} <= {doc.id for doc in published_corpus}:
            raise ValueError("published outcome is not of this store and scope")
    else:
        published_entries = [
            entry for doc in published_corpus for entry in section_index.entries_for_doc(doc)
        ]
    entries = published_entries + [
        entry for doc in candidates for entry in section_index.entries_for_doc(doc)
    ]
    outcome = _search_core(corpus, link_documents(docs, scope), query, entries, exact=exact)
    wanted = {doc.id for doc in candidates}
    return [hit.doc for hit in outcome.hits if hit.doc.id in wanted]


def matching_withheld(
    withheld: list[Doc],
    docs: list[Doc],
    query: str,
    scope: Scope | None,
    published: SearchOutcome,
    *, exact: bool = False,
) -> list[Doc]:
    """Which of `withheld`, records the ranking leaves out because nothing says they are current,
    this query would find. Each is matched alone: copies of one id would share their sections."""
    corpus = ranking_corpus(docs, scope)
    found = []
    for doc in withheld:
        if not _within_reach(doc, scope):
            continue
        entries = published.entries + section_index.entries_for_doc(doc)
        outcome = _search_core([*corpus, doc], [], query, entries, exact=exact)
        if any(match.doc is doc for match in [*outcome.hits, *outcome.superseded_notes]):
            found.append(doc)
    return found


def _alias_match(
    aliases: list[str], phrase: str, words: list[_QueryWord]
) -> tuple[list[str], bool]:
    best = []
    for alias in aliases:
        name = " ".join(normalize_token(alias).split())
        if name == phrase:
            return [w.original for w in words], True
        if not contains_literal(phrase, name, exact=True):
            continue
        tokens = set(tokenize_raw(name))
        covered = [w.original for w in words if w.original in tokens]
        if (len(covered), covered) > (len(best), best):
            best = covered
    return best, False


def _exact_hits(corpus: list[Doc], query: str, entries: list[SectionEntry]) -> list[Hit]:
    phrase = " ".join(normalize_token(query).split())

    def matches(value: str) -> bool:
        return contains_literal(" ".join(normalize_token(value).split()), phrase, exact=True)

    words = list(dict.fromkeys(tokenize_raw(phrase)))
    strength = Strength(False, tuple(words), len(words), tuple(words))
    sections: dict[str, list[SectionHit]] = {}
    for entry in entries:
        section = entry.section
        if matches(section.heading) or matches(section.body):
            sections.setdefault(entry.doc_id, []).append(SectionHit(section, 1.0, words))

    hits = []
    for doc in corpus:
        values = {"id": [doc.id], "title": [doc.title], "entities": doc.entities, "tags": doc.tags}
        fields = {name: words for name, items in values.items() if any(map(matches, items))}
        found = sections.get(doc.id, [])
        if not fields and not found:
            continue
        score = sum(FIELD_WEIGHTS[name] for name in fields) + float(bool(found))
        if found:
            fields[found[0].section.locator] = words
        hits.append(Hit(doc, score, fields, section_hits=found, strength=strength))
    hits.sort(key=lambda hit: (-hit.score, -_date_ordinal(hit.doc), hit.doc.id))
    return hits


def _search_core(
    corpus: list[Doc],
    store_docs: list[Doc],
    query: str,
    entries: list[SectionEntry],
    *, exact: bool = False,
) -> SearchOutcome:
    """Ranks `corpus`; `store_docs` only resolves a superseded document's successor."""
    if exact:
        return _partition_hits(_exact_hits(corpus, query, entries), store_docs, False)
    query_tokens = _build_query_tokens(query)
    query_words = _build_query_words(query)
    names = _compound_names(query)
    body_scores = _body_scores_from_entries(
        entries, query_tokens, query, {word.original for word in query_words}, names
    )

    phrase = " ".join(normalize_token(query).split())
    full_aliases = set()
    scored: list[Hit] = []
    for doc in corpus:
        spine_value, matched_fields = _spine_score(query_tokens, doc)
        body_value, section_hits = body_scores.get(doc.id, (0.0, []))
        if doc.aliases and query_words:
            covered, full = _alias_match(doc.aliases, phrase, query_words)
            if covered:
                matched_fields["aliases"] = covered
                alias_value = FIELD_WEIGHTS["title"] * len(covered) / len(query_words)
                spine_value = max(spine_value, alias_value)
                if full:
                    full_aliases.add(doc.id)

        if not matched_fields and body_value <= 0:
            continue

        matched = {t for tokens in matched_fields.values() for t in tokens}
        matched.update(t for section_hit in section_hits for t in section_hit.matched_tokens)
        if section_hits:
            # only the winning section is named on the explainability line;
            # section_hits itself still carries the full list to the renderer
            winner = section_hits[0]
            matched_fields[winner.section.locator] = list(winner.matched_tokens)

        strength = _strength(query_words, names, doc, matched, section_hits)
        if doc.id in full_aliases:
            strength = Strength(False, strength.covered, strength.n_words, strength.covered)
        scored.append(
            Hit(
                doc=doc,
                score=spine_value + body_value,
                matched_fields=matched_fields,
                section_hits=section_hits,
                strength=strength,
            )
        )

    # reliable finds first, then -score, -date, id: a full deterministic order. BM25 scores
    # shift with corpus size, so golden tests pin order/membership, never an absolute score.
    scored.sort(key=lambda h: (h.weak, -h.score, -_date_ordinal(h.doc), h.doc.id))

    # a single restricted token whose entity match clusters into 2+ differing
    # full forms is ambiguous; keep one representative per cluster (§7)
    ambiguous = False
    if len(query_tokens) == 1 and query_tokens[0].restricted:
        short_token = query_tokens[0].text
        entity_matches = [
            h
            for h in scored
            if short_token in _doc_field_index(h.doc)["entities"][0]
        ]
        clusters: dict[str, Hit] = {}
        clustered_ids: set[str] = set()
        for h in entity_matches:
            key = _cluster_key_for_short_token(short_token, h.doc)
            if key is None:
                continue
            # every cluster member is collapsed, whatever its status — but only a document
            # that can be output may represent one. The status partition runs below, so a
            # superseded representative collapses its cluster-mates and is then dropped
            # itself, taking an active document out of the results with it
            clustered_ids.add(h.doc.id)
            if h.doc.status == "superseded":
                continue
            if key not in clusters or h.score > clusters[key].score:
                clusters[key] = h
        if len(clusters) > 1:
            ambiguous = True
            rep_ids = {h.doc.id for h in clusters.values()}
            # collapse each cluster to its representative; any hit that
            # matched some other way stays in the ranking
            scored = [
                h for h in scored
                if h.doc.id not in clustered_ids or h.doc.id in rep_ids or h.doc.id in full_aliases
            ]
            for h in scored:
                h.ambiguous = h.doc.id in rep_ids

    if len(full_aliases) > 1 and len(tokenize_raw(phrase)) == 1:
        collisions = [h for h in scored if h.doc.id in full_aliases and h.doc.status == "active"]
        if len(collisions) > 1:
            ambiguous = True
            for hit in collisions:
                hit.ambiguous = True

    return _partition_hits(scored, store_docs, ambiguous)


def _partition_hits(scored: list[Hit], store_docs: list[Doc], ambiguous: bool) -> SearchOutcome:
    docs_by_id = {d.id: d for d in store_docs}
    hits: list[Hit] = []
    superseded_notes: list[SupersededNote] = []

    for h in scored:
        if h.doc.status == "superseded":
            successor = docs_by_id.get(h.doc.superseded_by) if h.doc.superseded_by else None
            onward, loops = _onward(h.doc, successor, docs_by_id)
            superseded_notes.append(SupersededNote(
                doc=h.doc, successor=successor, score=h.score, strength=h.strength,
                onward=onward, loops=loops,
            ))
            continue
        hits.append(h)

    return SearchOutcome(hits=hits, ambiguous=ambiguous, superseded_notes=superseded_notes)


def _onward(
    doc: Doc, successor: Doc | None, docs_by_id: dict[str, Doc]
) -> tuple[tuple[Doc, ...], bool]:
    """The chain past `successor` to the first document not superseded, or to where it breaks:
    `(documents, loops)`."""
    onward: list[Doc] = []
    seen = {doc.id}
    current = successor
    while current is not None and current.status == "superseded" and current.superseded_by:
        seen.add(current.id)
        if current.superseded_by in seen:
            return tuple(onward), True
        current = docs_by_id.get(current.superseded_by)
        if current is not None:
            onward.append(current)
    return tuple(onward), False


def _role_index_from_entries(entries: list[SectionEntry]) -> dict[str, dict[str, Section]]:
    """`doc_id -> {canonical role: Section}`, from the section index a search already parsed."""
    index: dict[str, dict[str, Section]] = {}
    # two passes: a role named by a section's own heading wins over one inherited from an
    # oversized parent, wherever each sits in the document
    for inherited_ok in (False, True):
        for entry in entries:
            section = entry.section
            if section.canonical is None:
                continue
            if not inherited_ok and role_is_inherited(section):
                continue
            # a doc is not expected to carry the same role twice; ties keep the
            # first in document order rather than being silently overwritten
            index.setdefault(entry.doc_id, {}).setdefault(section.canonical, section)
    return index


def search_with_role_sections(
    docs: list[Doc], query: str, scope: Scope | None = None, *, exact: bool = False
) -> tuple[SearchOutcome, dict[str, dict[str, Section]]]:
    """`search()` plus a `doc_id -> {role: Section}` map built from the same parse."""
    outcome = search(docs, query, scope, exact=exact)
    return outcome, _role_index_from_entries(outcome.entries)


def role_coverage(docs: list[Doc]) -> dict[str, int]:
    """role -> searchable documents carrying it, with 0 present so "zero" and "never checked"
    differ."""
    searchable = [d for d in docs if d.status not in _NEVER_PRIMARY]
    entries = _build_section_index(searchable, docs)
    role_map = _role_index_from_entries(entries)
    counts = {role: 0 for role in CANONICAL_ROLES}
    for roles in role_map.values():
        for role in roles:
            counts[role] += 1
    return counts


def _date_ordinal(doc: Doc) -> int:
    return doc.date.toordinal()
