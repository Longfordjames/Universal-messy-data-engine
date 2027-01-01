"""Synthetic response sequences. No network requests or external snapshots."""

from functools import partial
from random import Random
from typing import Any

_IDS = [f"CVE-2099-{n:04d}" for n in range(1, 9)]


def _osv_batch(rng: Random):
    bad, paged, _empty, good = rng.sample(range(4), 4)
    rows: list[Any] = [{} for _ in range(4)]
    rows[bad] = rng.choice([None, {"error": "busy"}, {"vulns": [{}]}])
    rows[paged] = {"vulns": [{"id": "LOCAL-A"}], "next_page_token": "next"}
    rows[good] = {"vulns": [{"id": "LOCAL-B"}]}
    final = {"vulns": [{"id": "LOCAL-C"}, {"id": "LOCAL-A"}]}
    yield "partial", {"results": rows}
    yield "continuation", final
    yield "paged", {"results": [rows[paged]]}
    yield "repeated", rows[paged]


def _epss_gap(rng: Random):
    a, b, _missing = rng.sample(_IDS, 3)
    score = rng.randint(1, 999) / 1000
    rows = [{"cve": a.lower(), "epss": str(score)}, {"epss": "1"}, {"cve": b, "epss": 0}]
    rng.shuffle(rows)
    yield "missing", {"total": len(rows), "data": rows}


def _epss_swapped_id(rng: Random):
    a, b, other = rng.sample(_IDS, 3)
    value = rng.randint(1, 999) / 1000
    sound = {"cve": a, "epss": "0.25"}
    extra = {"cve": other, "epss": "0.4"}
    rows = [sound, extra, {"cve": str(value), "epss": b}]
    rng.shuffle(rows)
    clean = [extra, sound, {"cve": b, "epss": str(value)}]
    yield "swapped", {"data": rows}
    yield "retry", {"data": clean}


def _epss_conflict(rng: Random):
    a, b = rng.sample(_IDS, 2)
    value = rng.randint(1, 49) / 100
    rows = [{"cve": a, "epss": v} for v in (value, 1 - value, value)]
    rows.append({"cve": b, "epss": value})
    rng.shuffle(rows)
    yield "conflict", {"data": rows}


def _epss_error(rng: Random):
    key = rng.choice(_IDS)
    clean = {"status": "OK", "data": [{"cve": key, "epss": 0.5}]}
    for rows in ([], clean["data"]):
        yield "error", {"status": "OK", "error": "timeout", "data": rows}
        yield "retry", clean


def _nvd_keys(rng: Random):
    a, b = rng.sample(_IDS, 2)
    valid = [{"cve": {"id": " " + a.lower() + "\t"}}, {"cve": {"id": b}}]
    clean = {"startIndex": 0, "resultsPerPage": 2, "totalResults": 2, "vulnerabilities": valid}
    for token in ("N/A", "CVE-1", "Analyzed", "\ufeff" + a, "LOCAL-2099-0001", a):
        rows = [*valid, {"cve": {"id": token}}]
        rng.shuffle(rows)
        bad = dict(clean, resultsPerPage=3, totalResults=3, vulnerabilities=rows)
        yield "invalid", bad
        yield "retry", clean


def _nvd_error(rng: Random):
    key = rng.choice(_IDS)
    clean = {"startIndex": 0, "resultsPerPage": 0, "totalResults": 0, "vulnerabilities": []}
    bad = dict(clean, error="timeout")
    positive = {"totalResults": 1, "vulnerabilities": [{"cve": {"id": key}}], "error": {"code": 1}}
    yield "error", bad
    yield "empty", clean
    yield "error", bad
    yield "error", positive
    yield "retry", clean


def _nvd_pages(rng: Random):
    ids = rng.sample(_IDS, rng.randint(3, 7))
    split = len(ids) - 1
    rows = [{"cve": {"id": key}} for key in ids]
    header = {"totalResults": len(ids), "resultsPerPage": split}
    first = {**header, "startIndex": 0, "vulnerabilities": rows[:split]}
    last = {**header, "startIndex": split, "vulnerabilities": rows[split:]}
    damaged = {**last, "vulnerabilities": rng.choice([[], [rng.choice(rows[:split])]])}
    yield "first", first
    yield "damaged", damaged
    yield "restart", first
    yield "last", last


def _nvd_lookup(rng: Random):
    wanted, other = rng.sample(_IDS, 2)
    wrong = {"totalResults": 1, "vulnerabilities": [{"cve": {"id": other}}]}
    empty = {"totalResults": 1, "vulnerabilities": []}
    correct = {"vulnerabilities": [{"cve": {"id": wanted}}]}
    yield "mismatch", wrong
    yield "missing", empty
    yield "retry", correct


def _euvd_dump(rng: Random):
    key = rng.choice(_IDS)
    a = {"cveId": key, "euvdId": "EUVD-2099-1", "sources": "cisa_kev"}
    b = {"cveId": key.lower(), "euvdId": "EUVD-2099-2", "sources": ["eukev_kev"]}
    rows = [a, b, rng.choice([a, b]), {}]
    rng.shuffle(rows)
    yield "conflict", {rng.choice(["data", "items"]): rows}


def _euvd_detail(rng: Random):
    wanted, other = rng.sample(_IDS, 2)
    listing = [{"cveId": wanted, "euvdId": "EUVD-2099-1", "sources": ["cisa_kev"]}]
    valid = {
        "id": "EUVD-2099-1",
        "aliases": f"{other}\r\n {wanted.lower()}\t",
        "epss": rng.randint(1, 99),
    }
    wrong = [{**valid, "aliases": other}, {**valid, "id": "EUVD-2099-2"}]
    rng.shuffle(wrong)
    yield "listing", listing
    for row in wrong:
        yield "mismatch", row
    yield "retry", valid


def _euvd_error(rng: Random):
    key = rng.choice(_IDS)
    valid = {"id": "EUVD-2099-1", "aliases": key, "epss": 20}
    yield "error", dict(valid, error={"code": 1}, epss=80)
    yield "retry", valid


def _kev_retry(rng: Random):
    keys = rng.sample(_IDS, rng.randint(3, 7))
    rows = [{"cveID": key} for key in keys]
    old = {
        "catalogVersion": "old",
        "dateReleased": "2025-01-01",
        "count": len(rows),
        "vulnerabilities": rows,
    }
    new = {**old, "catalogVersion": "new", "dateReleased": "2025-01-02"}
    short = rows.copy()
    short.pop(rng.randrange(len(short)))
    yield "original", old
    yield "truncated", {**new, "vulnerabilities": short}
    yield "retry", new


def cases():
    return {
        "osv-batch": _osv_batch,
        "epss-gap": _epss_gap,
        "epss-swapped-id": _epss_swapped_id,
        "epss-conflict": _epss_conflict,
        "epss-error": _epss_error,
        "nvd-keys": _nvd_keys,
        "nvd-error": _nvd_error,
        "nvd-pages": _nvd_pages,
        "nvd-lookup": _nvd_lookup,
        "euvd-dump": _euvd_dump,
        "euvd-detail": _euvd_detail,
        "euvd-error": _euvd_error,
        "kev-retry": _kev_retry,
    }


_CVE = "CVE-2099-0001"
_OTHER = "CVE-2099-0002"


def _frames(source: str, rng: Random) -> tuple[object, object, object]:
    """Return an original, a plausible but invalid replacement, and a different valid response."""
    if source == "kev":
        row = {"cveID": _CVE}
        catalog = {"catalogVersion": "2026.12.30", "count": 1, "vulnerabilities": [row]}
        newer = dict(
            catalog, catalogVersion="2026.12.31", count=2, vulnerabilities=[row, {"cveID": _OTHER}]
        )
        damage = rng.choice(
            [dict(newer, count=3), dict(newer, vulnerabilities=[row, row]), dict(catalog, count=True)]
        )
        return catalog, damage, newer
    if source == "epss":
        score = {"cve": _CVE, "epss": "0.125"}
        page = {"status": "OK", "offset": 0, "total": 1, "data": [score]}
        out_of_range = dict(page, data=[dict(score, epss="1.5")])
        invalid = rng.choice(
            [dict(page, total=2), dict(page, status="ERROR"), dict(page, error="timeout"), out_of_range]
        )
        return page, invalid, dict(page, data=[dict(score, epss="0.25")])
    if source == "nvd":
        cve = {"id": _CVE, "lastModified": "2026-12-30T00:00:00Z"}
        result = {
            "startIndex": 0,
            "resultsPerPage": 1,
            "totalResults": 1,
            "vulnerabilities": [{"cve": cve}],
        }
        wrong = dict(result, vulnerabilities=[{"cve": {"id": _OTHER}}])
        changed = dict(
            result, vulnerabilities=[{"cve": dict(cve, lastModified="2026-12-31T00:00:00Z")}]
        )
        broken = rng.choice(
            [
                wrong,
                dict(result, startIndex=1),
                dict(result, vulnerabilities=[]),
                dict(changed, error="busy"),
            ]
        )
        return result, broken, changed
    if source == "euvd":
        first = {"cveId": _CVE, "euvdId": "EUVD-2099-0001", "dateAdded": "2026-12-30"}
        second = dict(first, cveId=_OTHER, euvdId="EUVD-2099-0002")
        conflict = rng.choice(
            [
                {"euvdId": "EUVD-2099-0002"},
                dict(first, dateAdded="2026-12-31"),
                dict(first, euvdId="EUVD-2099-0003"),
            ]
        )
        return [first], [first, conflict], [first, second]
    item = {"id": "LOCAL-0001", "modified": "2026-12-30T00:00:00Z"}
    response = {"vulns": [item]}
    bad = rng.choice(
        [dict(response, next_page_token=42), dict(response, error="failed"), {"vulns": [{}]}]
    )
    return response, bad, {"vulns": [dict(item, modified="2026-12-31T00:00:00Z")]}


def _replay(source: str, rng: Random):
    yield from zip(("original", "damaged", "retry"), _frames(source, rng), strict=True)


def recovery():
    return {source: partial(_replay, source) for source in ("osv", "nvd", "kev", "euvd", "epss")}
