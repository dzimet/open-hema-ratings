"""Fighter identity: name normalization, fuzzy candidates, merge support.

Pure matching logic (no DB) lives here so it stays testable; the DB-backed
`candidates()` wrapper sits in services to avoid circular imports.
"""
import re
import unicodedata

PARTICLES = {"van", "von", "der", "den", "de", "del", "da", "dos", "du",
             "la", "le", "el", "al"}

PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(name):
    """Lowercase, strip diacritics/punctuation, drop honorifics/particles,
    collapse whitespace. Deterministic; used for matching and alias keys."""
    s = unicodedata.normalize("NFD", name)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = PUNCT.sub(" ", s.lower())
    toks = [t for t in s.split() if t not in PARTICLES and t not in
            ("mr", "mrs", "ms", "mx", "dr")]
    return " ".join(toks)


def trigrams(s):
    padded = f"  {s} "
    return {padded[i:i + 3] for i in range(len(padded) - 2)}


def _token_sim(a, b):
    """Soft token overlap: each token in `a` matched to its best token in
    `b` by trigram Jaccard, averaged; symmetrized."""
    ta, tb = a.split(), b.split()
    if not ta or not tb:
        return 0.0

    def best(src, dst):
        tot = 0.0
        for t in src:
            tt = trigrams(t)
            tot += max((len(tt & trigrams(u)) / len(tt | trigrams(u))
                        for u in dst), default=0.0)
        return tot / len(src)

    return (best(ta, tb) + best(tb, ta)) / 2


def similarity(a, b):
    """Multi-signal string similarity in [0, 1] (character + token order
    insensitive)."""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    ta, tb = trigrams(na), trigrams(nb)
    tri = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    tok = _token_sim(na, nb)
    sa, sb = set(na.split()), set(nb.split())
    sorted_a, sorted_b = " ".join(sorted(sa)), " ".join(sorted(sb))
    exact = 1.0 if na == nb or sorted_a == sorted_b else 0.0
    return 0.30 * tri + 0.40 * tok + 0.30 * exact
