"""Port of A_Memorix core/retrieval/sparse_bm25.py (AGPL-3.0).

Use its mixed phrases, Jieba search cuts and low-signal filters with
core/storage/metadata_fts.py::fts_search_bm25 and Aureus source checks.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from sqlite3 import Connection
from threading import Lock
from typing import TYPE_CHECKING

from aureus.memory.token_index import REBUILD_BATCH, bigrams, graph_initial, normalize_term

if TYPE_CHECKING:
    import jieba

_PHRASES = re.compile(r"[A-Za-z0-9_]+(?:[-.][A-Za-z0-9_]+)*|[\u3400-\u9fff]{2,}")
_LOW_SIGNAL_WORDS = """
我们 你们 他们 她们 它们 这个 那个 这些 那些
什么 怎么 哪个 哪里 为啥 为什么 怎么样 就是 还是
不是 是不是 还有 没有 已经 只是 可能 觉得 真的
确实 好像 如果 然后 知道 自己 一下 一个 这样
那样 现在 最近 今天 昨天 明天 刚才 之前 时候
当时 上次 以前 你说 我说 可以 记得 记住 记忆
还记得 你好 早上好 晚上好 大家 好的 谢谢 再见 哈哈
哈哈哈 嗯嗯 好吧 行了 明白 收到 好了 好啊 好呀
没事 我们的 了吧 对的 the and or is it
of to an yes no ok okay hello hi
咱们 继续 哪种 哪款 一款 一种 我练 你练 准备
看到 今晚
"""
_NOISE = frozenset(_LOW_SIGNAL_WORDS.split())
_WORD_BOUNDARIES = _NOISE.union(
    {"喜欢", "使用", "想用", "打算", "开始", "练习", "尝试", "用过", "试试"}
)
_DICTIONARY_LOCK = Lock()


@cache
def _load_tokenizer() -> "jieba.Tokenizer":
    """Load the bundled dictionary once off-loop. Do not write a global Jieba cache."""
    import jieba

    tokenizer = jieba.Tokenizer()
    tokenizer.FREQ, tokenizer.total = tokenizer.gen_pfdict(tokenizer.get_dict_file())
    tokenizer.initialized = True
    return tokenizer


def topic_terms(text: str, *, names: Sequence[str] = (), limit: int = 3) -> tuple[str, ...]:
    """Extract up to three terms off-loop. Display names confer no ownership."""
    if limit <= 0:
        return ()
    text = unicodedata.normalize("NFKC", text)
    terms: dict[str, str] = {}

    def offer(word: str) -> None:
        if (
            2 <= len(word) <= 20
            and word.casefold() not in _NOISE
            and not re.fullmatch(r"[啊哦嗯哎哈嘿呵嘻呀啦]+", word)
            and any(c.isalpha() for c in word)
        ):
            terms.setdefault(word.casefold(), word)

    for name in sorted(names, key=len, reverse=True):
        if name in text and name.isalnum():
            offer(name)
    with _DICTIONARY_LOCK:
        tokenizer = _load_tokenizer()
    words: list[str] = []
    fragments: list[str] = []
    matches = list(_PHRASES.finditer(text))
    for first, second in pairwise(matches):
        if first.end() != second.start() or first[0].isascii() == second[0].isascii():
            continue
        # Preserve mixed nouns, e.g. an ASCII model name immediately before a CJK noun.
        if first[0].isascii():
            word = next(tokenizer.cut(second[0]))
            if len(word) >= 2 and word not in _WORD_BOUNDARIES:
                offer(first[0] + word)
        else:
            word = list(tokenizer.cut(first[0]))[-1]
            if len(word) >= 2 and word not in _WORD_BOUNDARIES:
                offer(word + second[0])
    for match in matches:
        phrase = match[0]
        if phrase.isascii():
            offer(phrase)
            continue
        if phrase in _NOISE or re.fullmatch(r"[啊哦嗯哎哈嘿呵嘻呀啦]+", phrase):
            continue
        tokens = list(tokenizer.cut_for_search(phrase))
        words.extend(token for token in tokens if len(token) >= 2)
        if all(len(token) == 1 for token in tokens):
            fragments.extend(phrase[i : i + 2] for i in range(min(len(phrase) - 1, 3)))
    for word in sorted(words, key=len, reverse=True):
        offer(word)
    for fragment in fragments:
        offer(fragment)
    return tuple(terms.values())[: min(3, limit)]


@dataclass(frozen=True)
class RankedMatches:
    """A candidate list driving key lookups instead of text scans."""

    prefix: str
    parameters: tuple[str, ...]

    def source(self, table: str, identifier: str) -> str:
        """Keep the ranked postings on the outside of the primary-key join."""
        if not self.prefix:
            return table
        return f"matches CROSS JOIN {table} ON {identifier}=matches.entry_id"

    @property
    def scores(self) -> str:
        """Pass neutral scores to non-textual queries."""
        if not self.prefix:
            return "0 AS relevance,0.0 AS sparse_score"
        return "matches.relevance,matches.sparse_score"


def search_terms(keywords: Sequence[str]) -> tuple[str, ...]:
    """Deduplicate by the same normalization used for short-term indexing."""
    terms: dict[str, str] = {}
    for keyword in keywords:
        if len(keyword) >= 2 and len(normalized := normalize_term(keyword)) >= 2:
            terms.setdefault(normalized, keyword)
    return tuple(terms.values())


def _pending_summary(kind: str) -> str:
    table, column = (
        ("memory_summary_facts", "text")
        if kind == "summary"
        else ("memory_summary_deltas", "summary")
    )
    # Legacy facts and paragraphs have no trigram index. Expose a bounded recent page
    # until the background pass reaches the end. Apply matching only after LIMIT.
    return f"""pending_page AS MATERIALIZED (
        SELECT s.id, s.{column} AS text
        FROM memory_token_coverage c CROSS JOIN {table} s
        WHERE c.kind='{kind}' AND s.id > c.through_id AND s.id <= c.upper_id
        ORDER BY s.id DESC LIMIT {REBUILD_BATCH}
    ), pending AS MATERIALIZED (
        SELECT page.id,lower(coalesce(edit.edited_content,page.text)) AS text
        FROM pending_page page LEFT JOIN memory_edits edit
        ON edit.kind='{kind}' AND edit.entry_id=page.id
    ), """


def ranked_matches(keywords: Sequence[str], kind: str) -> RankedMatches:
    """Union BM25-ranked IDs and collapse duplicate projections before counting terms."""
    terms = search_terms(keywords)
    if not terms:
        return RankedMatches("", ())
    table = {
        "history": "memory_history_fts",
        "live": "memory_index",
        "candidate": "memory_extracted_fts",
    }.get(kind)
    selects: list[str] = []
    args: list[str] = []
    for index, term in enumerate(terms):
        if table and len(term) >= 3 and "\x00" not in term:
            # Use deployed long-term indexes even while the short-term coverage is partial.
            literal = '"' + term.replace('"', '""') + '"'
            originals = (
                f"SELECT {table}.rowid AS entry_id,{index} AS term,"
                f"bm25({table}) AS score FROM {table}"
            )
            if kind != "candidate":
                originals += f""" LEFT JOIN memory_edits e ON e.entry_id={table}.rowid
                    AND e.kind='{kind}' WHERE e.edited_content IS NULL AND"""
            else:
                originals += " WHERE"
            selects.append(originals + f" {table} MATCH ?")
            args.append(literal)
            if kind != "candidate":
                selects.append(f"""SELECT e.entry_id,{index},bm25(memory_edits_fts)
                    FROM memory_edits_fts CROSS JOIN memory_edits e ON e.id=memory_edits_fts.rowid
                    WHERE memory_edits_fts MATCH ? AND e.kind='{kind}'""")
                args.append(literal)
        # Live postings also retain the verified action label across maintainer edits.
        selects.append(f"""SELECT d.entry_id AS entry_id,{index} AS term,
                bm25(memory_token_fts) AS score FROM memory_token_fts
                CROSS JOIN memory_token_documents d ON d.id=memory_token_fts.rowid
                JOIN memory_token_coverage c ON c.kind=d.kind AND c.generation=d.generation
                WHERE memory_token_fts MATCH ? AND d.kind='{kind}'""")
        args.append('"' + bigrams(term) + '"')
        if not table and len(term) >= 3:
            selects.append(f"SELECT id,{index},0.0 FROM pending WHERE instr(text,?)>0")
            args.append(term.lower())
    pending = _pending_summary(kind) if not table and any(len(k) >= 3 for k in terms) else ""
    postings = " UNION ALL ".join(selects)
    prefix = f"""WITH {pending}postings AS MATERIALIZED ({postings}),
        matches AS MATERIALIZED (
            SELECT entry_id,count(*) AS relevance, sum(best) AS sparse_score
            FROM (SELECT entry_id,term,min(score) AS best FROM postings GROUP BY entry_id,term)
            GROUP BY entry_id) """
    return RankedMatches(prefix, tuple(args))


def graph_seed_deltas(connection: Connection, keywords: Sequence[str]) -> tuple[int, ...]:
    """Read possible seed IDs using the initial of each potential matching substring."""
    initials = dict.fromkeys(
        graph_initial(character)
        for word in keywords
        for character in normalize_term(word)
        if not character.isspace()
    )
    if not initials:
        return ()
    expression = " OR ".join(f'"{term}"' for term in initials)
    rows = connection.execute(
        f"""SELECT d.entry_id FROM memory_token_fts
            CROSS JOIN memory_token_documents d ON d.id=memory_token_fts.rowid
            JOIN memory_token_coverage c ON c.kind=d.kind AND c.generation=d.generation
            WHERE memory_token_fts MATCH ? AND d.kind='summary_delta'
            UNION SELECT id FROM (
                SELECT s.id FROM memory_token_coverage c CROSS JOIN memory_summary_deltas s
                WHERE c.kind='summary_delta' AND s.id>c.through_id AND s.id<=c.upper_id
                ORDER BY s.id DESC LIMIT {REBUILD_BATCH}
            )""",
        (expression,),
    )
    return tuple(row[0] for row in rows)
