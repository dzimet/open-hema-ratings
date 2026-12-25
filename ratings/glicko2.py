"""Glicko-2 rating engine (Glickman 2001), display scale (r ~ N(1500, 400^2)).

Pure functions only; the recompute job owns all persistence.
"""
import math
from collections import namedtuple

Q = math.log(10) / 400.0
S = 400.0 / math.log(10)  # 173.7178, display -> natural scale
EPS = 1e-6
TAU = 0.5
DEFAULT_VOL = 0.06

Player = namedtuple("Player", "r rd")


def g(rd):
    return 1.0 / math.sqrt(1 + 3 * rd * rd / (S * S * math.pi ** 2))


def expected(a_r, b_r, b_rd):
    """Expected score for A against B (win chance), per Glicko-2 E()."""
    return 1.0 / (1.0 + math.exp(-g(b_rd) * (a_r - b_r) / S))


def _illinois_eb(phi0, vol, dn, vn):
    """Solve f(v)=0 for the updated volatility (Illinois msg-2, revised);
    returns e^B."""
    a = math.log(vol * vol)
    dn2 = dn * dn

    def f(x):
        if x > 60:
            return -1.0
        if x < -700:
            return float("inf")
        ex = math.exp(x)
        return (0.5 * ex * (dn2 - phi0 * phi0 - vn - ex)
                / (phi0 * phi0 + vn + ex) ** 2) - (x - a) / (vol * vol)

    A, fA = a, f(a)
    if dn2 > phi0 * phi0 + vn:
        B = math.log(dn2 - phi0 * phi0 - vn)
    else:
        k = 1
        B = A - k * TAU
        while f(B) < 0 and k < 100:
            k += 1
            B = A - k * TAU
    fB = f(B)
    for _ in range(200):
        if abs(B - A) <= EPS:
            break
        denom = fB - fA
        C = A + (A - B) * fA / denom if denom else (A + B) / 2
        fC = f(C)
        if fC * fB <= 0:
            A, fA = B, fB
        else:
            fA /= 2
        B, fB = C, fC
    return math.exp(B)


def rate(player, results, vol=DEFAULT_VOL):
    """Batch-update one player's rating for one event.

    results: iterable of (opponent Player, score 1.0|0.0).
    Returns (new_r, new_rd). No results -> unchanged.
    """
    results = list(results)
    if not results:
        return player.r, player.rd
    if all(s == 0.5 for _, s in results):
        return player.r, player.rd

    gs = [g(opp.rd) for opp, _ in results]
    es = [expected(player.r, opp.r, opp.rd) for opp, _ in results]
    v = 1.0 / (Q * Q * sum(gj * gj * e * (1 - e) for gj, e in zip(gs, es)))
    delta = v * Q * sum(gj * (s - ej)
                        for gj, ej, (_, s) in zip(gs, es, results))

    phi0 = math.sqrt((player.rd / S) ** 2 + vol * vol)
    eb = _illinois_eb(phi0, vol, delta / S, v / (S * S))
    phi2 = 1.0 / (1.0 / (phi0 * phi0 + eb) + 1.0 / (v / (S * S)))
    new_rd = math.sqrt(phi2) * S
    new_r = player.r + new_rd * new_rd * delta / v
    return new_r, new_rd
