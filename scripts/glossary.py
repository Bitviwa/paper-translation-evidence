#!/usr/bin/env python3
"""Glossary mining, locking and consistency checking.

Subcommands:
    mine   Extract ranked candidate terms from segmented source text.
    lock   Validate a curated glossary CSV and freeze it as glossary.locked.json.
    hits   Show which segments mention which locked terms.
    check  Check translations against the locked glossary; compute consistency rate.

Glossary CSV columns (UTF-8, first row header):
    source_term,translation,allowed_variants,forbidden_variants,case_sensitive,match_plural,notes,evidence
Only source_term and translation are mandatory; list variants separated by ';'.
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ensure_dir,
    excerpt,
    load_segments,
    normalize_ws,
    setup_stdio,
    sha1_text,
    shorten,
    write_json,
    write_jsonl,
    write_text,
)

STOP = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "of", "to",
    "in", "on", "at", "by", "for", "with", "from", "as", "is", "are", "was",
    "were", "be", "been", "being", "am", "do", "does", "did", "done", "has",
    "have", "had", "having", "this", "that", "these", "those", "it", "its",
    "we", "our", "us", "they", "them", "their", "he", "she", "his", "her",
    "i", "you", "your", "which", "who", "whom", "whose", "what", "when",
    "where", "why", "how", "than", "so", "such", "not", "no", "nor", "can",
    "could", "may", "might", "must", "shall", "should", "will", "would",
    "also", "very", "more", "most", "less", "least", "some", "any", "all",
    "each", "every", "both", "few", "many", "much", "other", "others",
    "another", "into", "onto", "over", "under", "between", "among", "through",
    "during", "before", "after", "above", "below", "up", "down", "out", "off",
    "about", "against", "per", "via", "yet", "still", "here", "there", "only",
    "just", "even", "well", "however", "therefore", "thus", "hence", "while",
    "whereas", "although", "though", "because", "since", "whether", "within",
    "without", "upon", "toward", "towards", "including", "include", "includes",
    "included", "using", "use", "used", "uses", "based", "one", "two", "three",
    "first", "second", "third", "new", "novel", "recent", "recently", "can",
    "also", "may", "might", "e.g.", "i.e.", "et", "al", "al.", "fig", "figure",
    "table", "eq", "section", "respectively", "show", "shows", "shown", "propose",
    "proposed", "present", "presents", "paper", "study", "work", "method",
    "methods", "results", "result", "approach", "task", "tasks", "data",
    "models", "model", "state", "art", "large", "language", "different",
    "significant", "significantly", "important", "various", "several", "given",
    "due", "order", "case", "cases", "number", "numbers", "high", "low",
    "higher", "lower", "increase", "decrease", "improve", "improves", "improved",
    "performance", "experiments", "experiment", "evaluation", "analysis",
    "framework", "system", "systems", "training", "test", "testing", "set",
    "sets", "value", "values", "time", "times", "human", "users", "user",
}

ACRONYM_STOP = {
    "A", "AN", "THE", "AND", "OR", "OF", "IN", "ON", "AT", "BY", "FOR", "TO",
    "AS", "IS", "ARE", "BE", "IT", "WE", "US", "NO", "FIG", "FIGS", "TABLE",
    "TAB", "EQ", "EQS", "VOL", "PAGE", "ET", "AL", "VS", "II", "III", "IV",
    "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "PDF", "URL", "DOI",
    "HTTP", "HTTPS", "WWW", "HTML", "XML", "JSON", "CSV", "API", "SDK",
    "OK", "ID", "IDS", "SI", "S1", "S2", "USA", "UK", "EU", "UN", "GDP",
    "CEO", "CTO", "PM", "AM", "PM", "LET", "SEE", "NOTE", "ALL", "NOT",
}

GENERIC_WORDS = {
    "answer", "answers", "question", "questions", "sentence", "input", "inputs",
    "output", "outputs", "step", "steps", "number", "word", "words", "token",
    "approach", "approaches", "representation", "representations", "parameter",
    "parameters", "layer", "layers", "vector", "vectors", "training", "testing",
    "validation", "baseline", "baselines", "setting", "settings", "section",
    "table", "figure", "equation", "appendix", "average", "total", "score",
    "scores", "accuracy", "performance", "significant", "improvement", "improvements",
    "increase", "decrease", "comparison", "compared", "existing", "previous",
    "following", "proposed", "present", "presented", "shown", "given", "obtained",
    "achieve", "achieves", "achieved", "require", "requires", "required", "allow",
    "allows", "enable", "enables", "enabled", "consider", "considered", "describe",
    "describes", "described", "introduce", "introduces", "introduced", "predict",
    "predicts", "predicted", "predicting", "masked", "masking", "trained", "training",
}

TERM_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


# ---------------------------------------------------------------------------
# CSV / variants helpers
# ---------------------------------------------------------------------------

def parse_variants(value: str):
    if not value:
        return []
    parts = re.split(r"[;\uff1b|]", str(value))
    return [p.strip() for p in parts if p.strip()]


def read_glossary_csv(path):
    rows = []
    errors = []
    warnings = []
    seen = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
        except Exception:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        if not reader.fieldnames:
            return [], ["glossary CSV is empty or has no header row"], []
        alias = {
            "source_term": {"source_term", "source", "term", "en_term", "source term", "英文术语", "原文术语", "术语"},
            "translation": {"translation", "target", "target_term", "zh", "zh_term", "translation_term", "译文", "译名", "中文译名", "translation (zh)"},
            "allowed_variants": {"allowed_variants", "allowed", "variants", "accepted_variants", "允许变体"},
            "forbidden_variants": {"forbidden_variants", "forbidden", "banned_variants", "禁用译名", "禁止变体"},
            "case_sensitive": {"case_sensitive", "case-sensitive", "区分大小写"},
            "match_plural": {"match_plural", "plural", "复数匹配"},
            "notes": {"notes", "note", "备注"},
            "evidence": {"evidence", "source", "出处", "依据"},
        }
        colmap = {}
        norm_fields = {(fn or "").strip().lower(): fn for fn in reader.fieldnames}
        for canon, names in alias.items():
            for n in names:
                if n.lower() in norm_fields:
                    colmap[canon] = norm_fields[n.lower()]
                    break
        if "source_term" not in colmap or "translation" not in colmap:
            return [], [f"glossary CSV needs at least source_term and translation columns; found: {reader.fieldnames}"], []

        for rownum, raw in enumerate(reader, 2):
            def get(canon):
                fn = colmap.get(canon)
                return (raw.get(fn) or "").strip() if fn else ""
            src = get("source_term")
            tr = get("translation")
            if not src and not tr:
                continue
            if src.startswith("#") or src.startswith("//"):
                continue
            if not src:
                errors.append(f"row {rownum}: missing source_term")
                continue
            if not tr:
                errors.append(f"row {rownum}: term '{src}' has an empty translation")
                continue
            key = src.lower()
            if key in seen:
                prev = seen[key]
                if prev["translation"] != tr:
                    errors.append(f"row {rownum}: duplicate term '{src}' with conflicting translations '{prev['translation']}' vs '{tr}'")
                else:
                    warnings.append(f"row {rownum}: duplicate term '{src}' ignored (same translation)")
                continue
            cs_raw = get("case_sensitive").lower()
            if cs_raw:
                case_sensitive = cs_raw in ("1", "true", "yes", "y", "是")
            else:
                case_sensitive = any(ch.isupper() for ch in src)
            mp_raw = get("match_plural").lower()
            single_lower = bool(re.fullmatch(r"[a-z][a-z\- ]*", src))
            if mp_raw:
                match_plural = mp_raw in ("1", "true", "yes", "y", "是")
            else:
                match_plural = single_lower and " " not in src
            allowed = parse_variants(get("allowed_variants"))
            forbidden = parse_variants(get("forbidden_variants"))
            if tr in allowed:
                allowed = [a for a in allowed if a != tr]
            if tr in forbidden:
                errors.append(f"row {rownum}: term '{src}' lists its approved translation '{tr}' as forbidden")
            entry = {
                "source_term": src,
                "translation": tr,
                "allowed_variants": allowed,
                "forbidden_variants": forbidden,
                "case_sensitive": case_sensitive,
                "match_plural": match_plural,
                "notes": get("notes"),
                "evidence": get("evidence"),
                "row": rownum,
            }
            if re.fullmatch(r"[A-Za-z0-9\-\s]+", src) and tr == src:
                warnings.append(f"row {rownum}: translation equals source for '{src}' (allowed for proper nouns/acronyms only)")
            rows.append(entry)
            seen[key] = entry
    if not rows and not errors:
        errors.append("glossary has no usable entries")
    return rows, errors, warnings


def load_locked_glossary(path):
    import json
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, list):
        return {"version": "g0", "entries": data}
    return data


# ---------------------------------------------------------------------------
# Term matching
# ---------------------------------------------------------------------------

def _term_pattern(entry):
    term = entry["source_term"].strip()
    # flexible whitespace / hyphen between words
    chunks = [c for c in re.split(r"[\s\-]+", term) if c]
    body = r"[\s\-]+".join(re.escape(c) for c in chunks)
    pre = r"(?<![A-Za-z0-9])" if re.match(r"[A-Za-z0-9]", term) else ""
    post = r"(?![A-Za-z0-9])"
    if entry.get("match_plural") and re.search(r"[A-Za-z]$", term) and not re.search(r"[^aeiou]y$", term):
        body = body + r"(?:s|es)?"
    elif entry.get("match_plural") and term.endswith("y"):
        body = body[:-1] + r"(?:y|ies)"
    flags = 0 if entry.get("case_sensitive") else re.IGNORECASE
    try:
        return re.compile(pre + body + post, flags)
    except re.error:
        return re.compile(re.escape(term), flags)


def compile_glossary(entries):
    return [(entry, _term_pattern(entry)) for entry in entries]


def find_hits_in_text(text, compiled):
    hits = []
    for entry, pat in compiled:
        matches = list(pat.finditer(text))
        if matches:
            hits.append({"source_term": entry["source_term"], "translation": entry["translation"], "count": len(matches)})
    return hits


def segment_hits(segments, glossary):
    compiled = compile_glossary(glossary["entries"])
    per_segment = {}
    for seg in segments:
        if not seg.get("translatable", True):
            continue
        hits = find_hits_in_text(seg.get("source", ""), compiled)
        if hits:
            per_segment[seg["id"]] = hits
    return per_segment


def check_translations(segments, translations_map, glossary):
    entries = glossary["entries"]
    compiled = compile_glossary(entries)
    seg_by_id = {s["id"]: s for s in segments}
    term_stats = {
        e["source_term"]: {
            "source_term": e["source_term"], "translation": e["translation"],
            "segments": 0, "occurrences": 0, "compliant": 0, "missing": 0,
            "forbidden": 0, "variant_used": 0, "violations": [],
            "locators": [],
        }
        for e in entries
    }
    violations = []
    for seg in segments:
        if not seg.get("translatable", True):
            continue
        sid = seg["id"]
        hits = find_hits_in_text(seg.get("source", ""), compiled)
        if not hits:
            continue
        rec = translations_map.get(sid)
        tr = (rec or {}).get("translation", "") if isinstance(rec, dict) else str(rec or "")
        for hit in hits:
            entry = next(e for e in entries if e["source_term"] == hit["source_term"])
            st = term_stats[hit["source_term"]]
            st["segments"] += 1
            st["occurrences"] += hit["count"]
            if len(st["locators"]) < 4:
                st["locators"].append(seg["locator"])
            approved = entry["translation"]
            variants = entry.get("allowed_variants") or []
            # mask approved translation and allowed variants so a forbidden variant that is a
            # substring of the locked translation (e.g. 并行化 inside 可并行化) is not flagged
            masked = tr
            for keep in sorted([approved] + [v for v in variants if v], key=len, reverse=True):
                if keep:
                    masked = masked.replace(keep, " ")
            cs = bool(entry.get("case_sensitive", False))
            forbidden_hits = []
            for v in (entry.get("forbidden_variants") or []):
                if not v:
                    continue
                is_forb = (v in masked) if cs else (v.lower() in masked.lower())
                if is_forb:
                    forbidden_hits.append(v)
            if not tr.strip():
                kind = "no_translation"
            elif forbidden_hits:
                kind = "forbidden" if not (approved in tr or any(v in tr for v in variants)) else "mixed_forbidden"
            elif approved in tr:
                kind = "ok"
            else:
                used_variant = next((v for v in variants if v in tr), None)
                if used_variant:
                    kind = "ok_variant"
                    st["variant_used"] += 1
                else:
                    kind = "missing"
            if kind in ("ok", "ok_variant"):
                st["compliant"] += 1
            else:
                if kind in ("forbidden", "mixed_forbidden"):
                    st["forbidden"] += 1
                elif kind == "missing":
                    st["missing"] += 1
                else:
                    st["missing"] += 1
                v = {
                    "segment_id": sid,
                    "locator": seg["locator"],
                    "source_term": hit["source_term"],
                    "expected_translation": approved,
                    "allowed_variants": variants,
                    "kind": kind,
                    "forbidden_hit": forbidden_hits,
                    "occurrences_in_source": hit["count"],
                    "source_excerpt": excerpt(seg.get("source", ""), hit["source_term"], 50),
                    "translation_excerpt": excerpt(tr, forbidden_hits[0] if forbidden_hits else "", 50) if tr else "",
                    "fix_hint": (
                        f"将本段中的「{hit['source_term']}」统一改为锁定译名「{approved}」"
                        + (f"（禁用：{'、'.join(forbidden_hits)}）" if forbidden_hits else "")
                    ),
                }
                violations.append(v)
                st["violations"].append({"segment_id": sid, "locator": seg["locator"], "kind": kind})
    totals = {
        "pairs": sum(s["segments"] for s in term_stats.values()),
        "occurrences": sum(s["occurrences"] for s in term_stats.values()),
        "compliant": sum(s["compliant"] for s in term_stats.values()),
        "missing": sum(s["missing"] for s in term_stats.values()),
        "forbidden": sum(s["forbidden"] for s in term_stats.values()),
        "variant_used": sum(s["variant_used"] for s in term_stats.values()),
    }
    totals["consistency_rate"] = round(totals["compliant"] / totals["pairs"], 4) if totals["pairs"] else None
    terms_out = []
    for st in term_stats.values():
        rate = (st["compliant"] / st["segments"]) if st["segments"] else None
        terms_out.append({
            "source_term": st["source_term"], "translation": st["translation"],
            "segments": st["segments"], "occurrences": st["occurrences"],
            "compliant": st["compliant"], "missing": st["missing"], "forbidden": st["forbidden"],
            "variant_used": st["variant_used"],
            "consistency_rate": round(rate, 4) if rate is not None else None,
            "sample_locators": st["locators"],
            "violations": st["violations"][:20],
        })
    return {
        "glossary_version": glossary.get("version", ""),
        "entry_count": len(entries),
        "totals": totals,
        "terms": terms_out,
        "violations": violations,
    }


# ---------------------------------------------------------------------------
# Candidate mining
# ---------------------------------------------------------------------------

def mine_candidates(segments, max_candidates=60, min_freq=2):
    gram_stats = {}
    contexts = defaultdict(list)
    def_seen = {}
    acronym_defs = {}

    def consider(gram_tokens, surface, locator, kind_hint=""):
        key_tokens = [t.lower() for t in gram_tokens]
        if len(key_tokens) == 1 and re.fullmatch(r"[a-z]{4,}s", key_tokens[0]) and not key_tokens[0].endswith(("ss", "is", "us")):
            key_tokens[0] = key_tokens[0][:-1]
        key = " ".join(key_tokens)
        if key not in gram_stats:
            gram_stats[key] = {
                "key": key, "surface": surface, "count": 0, "segments": set(),
                "first_locator": locator, "kind": "phrase", "acronym_forms": set(),
            }
        st = gram_stats[key]
        st["count"] += 1
        st["segments"].add(locator)
        if len(contexts[key]) < 2:
            contexts[key].append(locator)
        if len(surface) > len(st["surface"]) and not surface.isupper():
            st["surface"] = surface

    for seg in segments:
        if not seg.get("translatable", True) or seg["type"] in ("reference", "equation"):
            continue
        text = seg.get("source", "")
        loc = seg["locator"]
        # definition patterns: "Full Term (ACR)"
        for m in re.finditer(r"([A-Za-z][A-Za-z0-9\-\s]{2,60}?)\s*\(([A-Z][A-Za-z0-9\-]{1,9})\)", text):
            full = normalize_ws(m.group(1))
            acr = m.group(2)
            acr_clean = re.sub(r"s$", "", acr) if acr.endswith("s") and len(acr) > 3 else acr
            full_words = full.split()
            # trim leading stopwords
            while full_words and full_words[0].lower() in STOP:
                full_words.pop(0)
            clause_markers = (" is ", " are ", " was ", " were ", " be ", " been ", " has ", " had ",
                              " we ", " which ", " that ", " used ", " using ", " can ", " may ", " will ",
                              " has been ", " have been ")
            if (
                2 <= len(full_words) <= 7 and len(full) <= 70
                and not any(m in (" " + full.lower() + " ") for m in clause_markers)
            ):
                full = " ".join(full_words)
                def_seen[full.lower()] = acr_clean
                acronym_defs[acr_clean] = full
                consider(full_words, full, loc, "definition")
        for sent in SENT_SPLIT_RE.split(text):
            toks = TERM_TOKEN_RE.findall(sent)
            if len(toks) < 2:
                continue
            for n in range(1, 5):
                for i in range(0, len(toks) - n + 1):
                    gram = toks[i:i + n]
                    # trim leading/trailing stopwords and single chars
                    while gram and (gram[0].lower() in STOP or len(gram[0]) < 2 and not gram[0].isupper()):
                        gram = gram[1:]
                    while gram and (gram[-1].lower() in STOP or len(gram[-1]) < 2 and not gram[-1].isupper()):
                        gram = gram[:-1]
                    if not gram or len(gram) > 4:
                        continue
                    if all(t.lower() in STOP for t in gram):
                        continue
                    if any(re.fullmatch(r"\d+", t) for t in gram):
                        continue
                    # acronym-only grams accepted; single short words only if acronym
                    if len(gram) == 1:
                        t = gram[0]
                        if not (t.isupper() and 2 <= len(t) <= 8) and len(t) < 4:
                            continue
                    consider(gram, " ".join(gram), loc)

    cands = []
    for key, st in gram_stats.items():
        surface = st["surface"]
        words = key.split()
        n = len(words)
        is_acronym = n == 1 and surface.isupper() and 2 <= len(surface) <= 8
        if is_acronym and surface in ACRONYM_STOP:
            continue
        seg_count = len(st["segments"])
        freq = st["count"]
        if is_acronym:
            if freq < min_freq:
                continue
            kind = "acronym"
            if surface in acronym_defs:
                kind = "acronym_defined"
        elif n == 1:
            if freq < max(5, min_freq + 3) or len(surface) < 5:
                continue
            low = surface.lower()
            if low in STOP or low in GENERIC_WORDS or (low.endswith("ed") and not low.endswith(("ted", "eed", "red")) is False):
                continue
            if low.endswith("ed") and len(low) <= 9:
                continue
            kind = "word"
        else:
            if freq < min_freq:
                continue
            if all(w.lower() in STOP or w.lower() in GENERIC_WORDS for w in surface.split()):
                continue
            kind = "phrase"
            # all words capitalized at sentence starts is unreliable; require either freq>=3 or title-case/acronym inside
            if freq < 3 and not any(w.isupper() and len(w) > 1 for w in surface.split()) and not any(ch.isupper() for ch in surface[1:]):
                # still allow if it appears in title/abstract/caption? keep with lower score
                pass
        if key in def_seen:
            kind = "defined_term"
        score = freq * (1 + 0.55 * (n - 1)) * (1.25 if is_acronym else 1.0)
        if kind in ("defined_term", "acronym_defined"):
            score *= 1.6
        if any(w.isupper() and len(w) > 1 for w in surface.split()):
            score *= 1.15
        cands.append({
            "candidate": surface,
            "key": key,
            "kind": kind,
            "count": freq,
            "segments": seg_count,
            "first_locator": st["first_locator"],
            "acronym_for": acronym_defs.get(surface, "") if is_acronym else "",
            "definition_acronym": def_seen.get(key, ""),
            "context": " | ".join(contexts[key]),
            "score": round(score, 2),
        })
    cands.sort(key=lambda c: (-c["score"], c["candidate"].lower()))
    # light de-duplication: drop shorter single words fully contained in a stronger multiword with similar support
    filtered = []
    for c in cands:
        if c["kind"] == "word":
            subsumed = any(
                c["key"] != o["key"] and c["key"] in o["key"].split() and o["count"] >= 0.7 * c["count"] and o["kind"] != "word"
                for o in cands[:120]
            )
            if subsumed and c["score"] < 20:
                continue
        filtered.append(c)
        if len(filtered) >= max_candidates:
            break
    for i, c in enumerate(filtered, 1):
        c["rank"] = i
    return filtered


def write_candidates_csv(path, cands):
    ensure_dir(Path(path).parent)
    fields = ["rank", "candidate", "kind", "count", "segments", "first_locator",
              "definition_acronym", "acronym_for", "suggested_translation", "notes", "context"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for c in cands:
            w.writerow({
                "rank": c["rank"], "candidate": c["candidate"], "kind": c["kind"],
                "count": c["count"], "segments": c["segments"], "first_locator": c["first_locator"],
                "definition_acronym": c.get("definition_acronym", ""), "acronym_for": c.get("acronym_for", ""),
                "suggested_translation": "", "notes": "", "context": c.get("context", ""),
            })


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_mine(args):
    segments, bad = load_segments(args.segments)
    cands = mine_candidates(segments, max_candidates=args.max, min_freq=args.min_freq)
    out_csv = args.out or str(Path(args.segments).parent / "glossary_candidates.csv")
    write_candidates_csv(out_csv, cands)
    print(f"wrote {len(cands)} candidates -> {out_csv}")
    for c in cands[:15]:
        extra = f" [acronym of {c['acronym_for']}]" if c.get("acronym_for") else ""
        print(f"  {c['rank']:>2}. {c['candidate']}  ({c['kind']}, n={c['count']}, segs={c['segments']}, {c['first_locator']}){extra}")
    return 0


def cmd_lock(args):
    entries, errors, warnings = read_glossary_csv(args.csv)
    if errors:
        for e in errors:
            print("ERROR:", e, file=sys.stderr)
        for w in warnings:
            print("WARN:", w, file=sys.stderr)
        print(f"LOCK FAILED: {len(errors)} error(s). Fix the CSV and rerun.", file=sys.stderr)
        return 1
    canon = "||".join(
        "{} => {} [allow:{}|forbid:{}|cs:{}|pl:{}]".format(
            e["source_term"], e["translation"], ",".join(e["allowed_variants"]),
            ",".join(e["forbidden_variants"]), e["case_sensitive"], e["match_plural"],
        )
        for e in entries
    )
    version = "g1-" + sha1_text(canon)[:8]
    locked = {
        "version": version,
        "created_from": str(args.csv),
        "entry_count": len(entries),
        "entries": entries,
        "warnings": warnings,
    }
    out = Path(args.out)
    write_json(out, locked)
    # also write a clean locked CSV next to the JSON
    clean_csv = out.with_suffix(".csv")
    fields = ["source_term", "translation", "allowed_variants", "forbidden_variants",
              "case_sensitive", "match_plural", "notes", "evidence"]
    with open(clean_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for e in entries:
            w.writerow({
                "source_term": e["source_term"], "translation": e["translation"],
                "allowed_variants": ";".join(e["allowed_variants"]),
                "forbidden_variants": ";".join(e["forbidden_variants"]),
                "case_sensitive": str(e["case_sensitive"]).lower(),
                "match_plural": str(e["match_plural"]).lower(),
                "notes": e.get("notes", ""), "evidence": e.get("evidence", ""),
            })
    print(f"LOCKED glossary version={version} entries={len(entries)} -> {out}")
    for w in warnings:
        print("WARN:", w)
    return 0


def cmd_hits(args):
    segments, _ = load_segments(args.segments)
    glossary = load_locked_glossary(args.glossary)
    per = segment_hits(segments, glossary)
    out = args.out or str(Path(args.glossary).parent / "glossary_hits.json")
    write_json(out, {"glossary_version": glossary.get("version"), "per_segment": per})
    n_seg = len(per)
    total = sum(h["count"] for hits in per.values() for h in hits)
    print(f"segments_with_glossary_hits={n_seg} total_hits={total} -> {out}")
    return 0


def cmd_check(args):
    segments, _ = load_segments(args.segments)
    glossary = load_locked_glossary(args.glossary)
    trans = {}
    if args.translations and Path(args.translations).exists():
        recs, _ = __import__("pipeline_lib").read_jsonl(args.translations, tolerant=True)
        trans = {r.get("id"): r for r in recs if isinstance(r, dict) and r.get("id")}
    result = check_translations(segments, trans, glossary)
    out = Path(args.out or (Path(args.glossary).parent / "glossary_check.json"))
    write_json(out, result)
    t = result["totals"]
    rate = "n/a" if t["consistency_rate"] is None else f"{t['consistency_rate'] * 100:.1f}%"
    print(f"glossary_check version={result['glossary_version']} pairs={t['pairs']} compliant={t['compliant']} missing={t['missing']} forbidden={t['forbidden']} consistency={rate} -> {out}")
    return 0


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Glossary mining / locking / consistency checking")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("mine", help="mine candidate terms from segments.jsonl")
    p.add_argument("--segments", required=True)
    p.add_argument("--out", default="")
    p.add_argument("--max", type=int, default=60)
    p.add_argument("--min-freq", type=int, default=2)
    p.set_defaults(func=cmd_mine)

    p = sub.add_parser("lock", help="validate glossary.csv and freeze it")
    p.add_argument("--csv", required=True)
    p.add_argument("--out", required=True, help="glossary.locked.json")
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("hits", help="map locked terms to segments")
    p.add_argument("--segments", required=True)
    p.add_argument("--glossary", required=True)
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_hits)

    p = sub.add_parser("check", help="check translations against locked glossary")
    p.add_argument("--segments", required=True)
    p.add_argument("--glossary", required=True)
    p.add_argument("--translations", default="")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_check)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
