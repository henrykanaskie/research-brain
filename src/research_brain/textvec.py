"""TF-IDF and word counts in plain numpy: what research_brain used scikit-learn (and with it SciPy, ~150 MB
of the install) for.

    TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True, min_df=1, max_df=0.9,
                    token_pattern=..., lowercase=True)
        .fit_transform(texts) -> Rows    .transform(texts) -> Rows    .get_feature_names_out() -> list[str]
    CountVectorizer(token_pattern=..., stop_words="english", lowercase=True)   (raw counts, no idf, no norm)
    ENGLISH_STOP_WORDS

The maths is scikit-learn's, so scores (and the thresholds tuned on them) stay the same: tokens from the
token pattern, stop words dropped before n-grams are formed, document frequency limits (an int is a count, a
float a share of the documents), smoothed idf = ln((1 + n) / (1 + df)) + 1, sublinear tf = 1 + ln(tf), rows
L2-normalised; terms in index order = sorted. ValueError when nothing is left to count, as scikit-learn.

Rows is a small compressed-row sparse matrix (data, indices, indptr) with what the callers need:
toarray(), rows of it (m[1:], m[[4, 2]]; m[3] is that row as a plain vector), m @ v for a plain vector v,
dot_row(q) = m @ q.T for a one-row q, mean(axis=0), row_sums(), nnz and shape. dots(a, b) = a @ b.T for two of them, or
two plain matrices. It is never written out in full: thousands of notes have most of a million different terms.
"""
from __future__ import annotations

import re
from collections import Counter

import numpy as np

DEFAULT_TOKENS = r"(?u)\b\w\w+\b"

# scikit-learn's English stop words (BSD licence; originally from the Glasgow Information Retrieval Group)
ENGLISH_STOP_WORDS = frozenset((
    "a", "about", "above", "across", "after", "afterwards", "again", "against", "all", "almost", "alone",
    "along", "already", "also", "although", "always", "am", "among", "amongst", "amoungst", "amount", "an",
    "and", "another", "any", "anyhow", "anyone", "anything", "anyway", "anywhere", "are", "around", "as",
    "at", "back", "be", "became", "because", "become", "becomes", "becoming", "been", "before", "beforehand",
    "behind", "being", "below", "beside", "besides", "between", "beyond", "bill", "both", "bottom", "but",
    "by", "call", "can", "cannot", "cant", "co", "con", "could", "couldnt", "cry", "de", "describe", "detail",
    "do", "done", "down", "due", "during", "each", "eg", "eight", "either", "eleven", "else", "elsewhere",
    "empty", "enough", "etc", "even", "ever", "every", "everyone", "everything", "everywhere", "except",
    "few", "fifteen", "fifty", "fill", "find", "fire", "first", "five", "for", "former", "formerly", "forty",
    "found", "four", "from", "front", "full", "further", "get", "give", "go", "had", "has", "hasnt", "have",
    "he", "hence", "her", "here", "hereafter", "hereby", "herein", "hereupon", "hers", "herself", "him",
    "himself", "his", "how", "however", "hundred", "i", "ie", "if", "in", "inc", "indeed", "interest", "into",
    "is", "it", "its", "itself", "keep", "last", "latter", "latterly", "least", "less", "ltd", "made", "many",
    "may", "me", "meanwhile", "might", "mill", "mine", "more", "moreover", "most", "mostly", "move", "much",
    "must", "my", "myself", "name", "namely", "neither", "never", "nevertheless", "next", "nine", "no",
    "nobody", "none", "noone", "nor", "not", "nothing", "now", "nowhere", "of", "off", "often", "on", "once",
    "one", "only", "onto", "or", "other", "others", "otherwise", "our", "ours", "ourselves", "out", "over",
    "own", "part", "per", "perhaps", "please", "put", "rather", "re", "same", "see", "seem", "seemed",
    "seeming", "seems", "serious", "several", "she", "should", "show", "side", "since", "sincere", "six",
    "sixty", "so", "some", "somehow", "someone", "something", "sometime", "sometimes", "somewhere", "still",
    "such", "system", "take", "ten", "than", "that", "the", "their", "them", "themselves", "then", "thence",
    "there", "thereafter", "thereby", "therefore", "therein", "thereupon", "these", "they", "thick", "thin",
    "third", "this", "those", "though", "three", "through", "throughout", "thru", "thus", "to", "together",
    "too", "top", "toward", "towards", "twelve", "twenty", "two", "un", "under", "until", "up", "upon", "us",
    "very", "via", "was", "we", "well", "were", "what", "whatever", "when", "whence", "whenever", "where",
    "whereafter", "whereas", "whereby", "wherein", "whereupon", "wherever", "whether", "which", "while",
    "whither", "who", "whoever", "whole", "whom", "whose", "why", "will", "with", "within", "without",
    "would", "yet", "you", "your", "yours", "yourself", "yourselves",
))


class Rows:
    """A compressed sparse row matrix: row i is data[indptr[i]:indptr[i+1]] at columns indices[...]."""

    def __init__(self, data: np.ndarray, indices: np.ndarray, indptr: np.ndarray, n_cols: int):
        self.data, self.indices, self.indptr = data, indices, indptr
        self.shape = (len(indptr) - 1, n_cols)

    @property
    def nnz(self) -> int:
        return int(self.indptr[-1] - self.indptr[0])

    def __len__(self) -> int:
        return self.shape[0]

    def __getitem__(self, key):
        if isinstance(key, (int, np.integer)):
            key = int(key) % self.shape[0]
            return self[key:key + 1].toarray()[0]
        if not isinstance(key, slice):
            rows = np.asarray(key, dtype=np.int64)
            n = np.diff(self.indptr)[rows]
            at = _runs(self.indptr[rows], n)
            return Rows(self.data[at], self.indices[at], np.concatenate(([0], np.cumsum(n))), self.shape[1])
        a, b, _ = key.indices(self.shape[0])
        b = max(a, b)
        lo, hi = self.indptr[a], self.indptr[b]
        return Rows(self.data[lo:hi], self.indices[lo:hi], self.indptr[a:b + 1] - lo, self.shape[1])

    def _row_ids(self) -> np.ndarray:
        return np.repeat(np.arange(self.shape[0]), np.diff(self.indptr))

    def toarray(self) -> np.ndarray:
        out = np.zeros(self.shape, dtype=self.data.dtype if self.data.size else np.float64)
        out[self._row_ids(), self.indices] = self.data
        return out

    def row_sums(self) -> np.ndarray:
        return np.bincount(self._row_ids(), weights=self.data, minlength=self.shape[0])

    def dot_row(self, q: "Rows") -> np.ndarray:
        """self @ q.T for a one-row q: one score per row of self."""
        dense = np.zeros(self.shape[1], dtype=np.float64)
        lo, hi = q.indptr[0], q.indptr[1]
        dense[q.indices[lo:hi]] = q.data[lo:hi]
        return np.bincount(self._row_ids(), weights=self.data * dense[self.indices], minlength=self.shape[0])

    def __matmul__(self, v: np.ndarray) -> np.ndarray:
        """self @ v for a plain vector: one number per row of self."""
        return np.bincount(self._row_ids(), weights=self.data * v[self.indices], minlength=self.shape[0])

    def mean(self, axis: int = 0) -> np.ndarray:
        """The average row."""
        return np.bincount(self.indices, weights=self.data, minlength=self.shape[1]) / max(1, self.shape[0])


def _runs(starts: np.ndarray, sizes: np.ndarray) -> np.ndarray:
    """The numbers start, start + 1, ... of each run, one run after the other."""
    ends = np.cumsum(sizes)
    return np.arange(int(ends[-1]) if len(ends) else 0) + np.repeat(starts - (ends - sizes), sizes)


def dots(a, b) -> np.ndarray:
    """a @ b.T, plain (a's rows x b's rows), for two Rows or two plain matrices."""
    return a @ b.T if isinstance(a, np.ndarray) else np.vstack([block for _, block in dot_blocks(a, b)])


def dot_blocks(a, b, size: int = 512):
    """(first row, those rows of a @ b.T) for a's rows, `size` at a time: so a big library's note by note table is never
    in memory whole. The few terms that most rows have are multiplied as a plain matrix, the many others through the list
    of the rows each one is in."""
    if isinstance(a, np.ndarray):
        for i in range(0, len(a), size):
            yield i, a[i:i + size] @ b.T
        return
    n = len(b)
    df = np.bincount(b.indices, minlength=b.shape[1])
    common = np.flatnonzero(df > max(64, n // 20))
    place = np.full(b.shape[1], -1)
    place[common] = np.arange(len(common))

    def plain(m, rows, cols, data):
        out = np.zeros((m, len(common)))
        out[rows, cols] = data
        return out
    rows, at = b._row_ids(), place[b.indices]
    often = at >= 0
    b_common = plain(n, rows[often], at[often], b.data[often]).T
    order = np.argsort(b.indices[~often], kind="stable")
    in_row, value = rows[~often][order], b.data[~often][order]       # each other term's rows, term by term
    df[common] = 0
    start = np.cumsum(df) - df
    for i in range(0, max(1, len(a)), size):
        part = a[i:i + size]
        rows, at = part._row_ids(), place[part.indices]
        often = at >= 0
        out = plain(len(part), rows[often], at[often], part.data[often]) @ b_common
        rows, terms, data = rows[~often], part.indices[~often], part.data[~often]
        hits = _runs(start[terms], df[terms])
        out += np.bincount(np.repeat(rows, df[terms]) * n + in_row[hits], minlength=len(part) * n,
                           weights=np.repeat(data, df[terms]) * value[hits]).reshape(len(part), n)
        yield i, out


class Seen:
    """What a caller that fits nearly the same texts again and again keeps from one time to the next: every text's words,
    as numbers. A save changes one text of thousands, and counting the words is most of the work."""

    def __init__(self):
        self.terms: dict[str, int] = {}
        self.texts: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # text -> (its terms, how often it has each)


class CountVectorizer:
    """Term counts per document (scikit-learn's CountVectorizer, for the options research_brain uses). With `seen`, the
    terms are in the order they were met in, not sorted."""

    def __init__(self, *, lowercase: bool = True, token_pattern: str = DEFAULT_TOKENS, stop_words=None,
                 ngram_range: tuple[int, int] = (1, 1), min_df: float | int = 1, max_df: float | int = 1.0, seen: Seen | None = None):
        self.lowercase, self.ngram_range = lowercase, ngram_range
        self.min_df, self.max_df = min_df, max_df
        self._token = re.compile(token_pattern)
        self._stop = ENGLISH_STOP_WORDS if stop_words == "english" else frozenset(stop_words or ())
        self._keep, self._seen = seen is not None, seen or Seen()
        self._column = np.zeros(0, dtype=np.int64)  # each term's column, -1 for one that is left out

    def _analyze(self, doc: str) -> list[str]:
        tokens = self._token.findall(doc.lower() if self.lowercase else doc)
        if self._stop:
            tokens = [t for t in tokens if t not in self._stop]
        lo, hi = self.ngram_range
        if hi == 1:
            return tokens
        out = list(tokens) if lo == 1 else []
        for n in range(max(lo, 2), min(hi, len(tokens)) + 1):
            out += [" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]
        return out

    def _words(self, text: str, learn: bool) -> tuple[np.ndarray, np.ndarray]:
        hit = self._seen.texts.get(text)
        if hit is None:
            count, terms = Counter(self._analyze(text or "")), self._seen.terms
            ids = [terms.setdefault(t, len(terms)) for t in count] if learn else [terms.get(t, -1) for t in count]
            hit = np.array(ids, dtype=np.int32), np.fromiter(count.values(), dtype=np.int32, count=len(count))
        return hit

    def _fit(self, texts) -> tuple[Rows, np.ndarray]:
        """The counts, and in how many texts each term is. Learns which terms there are (document-frequency limits applied)."""
        words = [self._words(t, True) for t in texts]
        self._seen.texts = dict(zip(texts, words)) if self._keep else {}  # (what is gone from the library goes here too)
        n, terms = len(words), self._seen.terms
        df = np.bincount(np.concatenate([w[0] for w in words]) if words else np.zeros(0, np.int32), minlength=len(terms))
        if not df.any():
            raise ValueError("empty vocabulary; perhaps the documents only contain stop words")
        hi = self.max_df if isinstance(self.max_df, int) and not isinstance(self.max_df, bool) else self.max_df * n
        lo = self.min_df if isinstance(self.min_df, int) and not isinstance(self.min_df, bool) else self.min_df * n
        if hi < lo:
            raise ValueError("max_df corresponds to < documents than min_df")
        kept = np.flatnonzero((df >= max(lo, 1)) & (df <= hi))
        if not len(kept):
            raise ValueError("After pruning, no terms remain. Try a lower min_df or a higher max_df.")
        if not self._keep:
            names = list(terms)
            kept = np.array(sorted(kept.tolist(), key=names.__getitem__))
        self._column = np.full(len(terms), -1)
        self._column[kept] = np.arange(len(kept))
        return self._matrix(words), df[kept].astype(np.float64)

    def _matrix(self, words: list[tuple[np.ndarray, np.ndarray]]) -> Rows:
        ids = np.concatenate([w[0] for w in words]) if words else np.zeros(0, np.int32)
        data = np.concatenate([w[1] for w in words]) if words else np.zeros(0, np.int32)
        rows = np.repeat(np.arange(len(words)), [len(w[0]) for w in words])
        known = (ids >= 0) & (ids < len(self._column))  # (a later fit with the same `seen` may have met more terms)
        columns = np.where(known, self._column[np.where(known, ids, 0)], -1) if len(self._column) else np.full(len(ids), -1)
        known = columns >= 0
        indptr = np.concatenate(([0], np.cumsum(np.bincount(rows[known], minlength=len(words))))).astype(np.int64)
        return Rows(data[known].astype(np.float64), columns[known], indptr, int(self._column.max(initial=-1)) + 1)

    def fit_transform(self, texts) -> Rows:
        return self._fit(texts)[0]

    def transform(self, texts) -> Rows:
        return self._matrix([self._words(t, False) for t in texts])

    @property
    def vocabulary_(self) -> dict[str, int]:
        return {t: int(c) for t, c in zip(self._seen.terms, self._column) if c >= 0}

    def get_feature_names_out(self) -> list[str]:
        vocabulary = self.vocabulary_
        return sorted(vocabulary, key=vocabulary.get)


class TfidfVectorizer(CountVectorizer):
    """TF-IDF with smoothed idf and L2-normalised rows (scikit-learn's defaults), optionally sublinear tf."""

    def __init__(self, *, sublinear_tf: bool = False, **kw):
        super().__init__(**kw)
        self.sublinear_tf = sublinear_tf
        self.idf_: np.ndarray | None = None

    def _weigh(self, m: Rows) -> Rows:
        data = m.data.copy()
        if self.sublinear_tf and data.size:
            data = np.log(data) + 1.0
        data *= self.idf_[m.indices]
        rows = m._row_ids()
        norms = np.sqrt(np.bincount(rows, weights=data * data, minlength=m.shape[0]))
        norms[norms == 0] = 1.0
        data /= norms[rows]
        return Rows(data, m.indices, m.indptr, m.shape[1])

    def fit_transform(self, texts) -> Rows:
        counts, df = self._fit(texts)
        self.idf_ = np.log((1.0 + len(counts)) / (1.0 + df)) + 1.0
        return self._weigh(counts)

    def transform(self, texts) -> Rows:
        return self._weigh(super().transform(texts))
