#!/usr/bin/env python3
"""Skill Vault: a mechanism-level skill library for agents.

Borrowed mechanism (no code copied): Voyager-style skill library --
verified behaviours are stored as retrievable skills; a task first
retrieves the most relevant skills, then acts.

Four rules against "too many skills, which one do I use":
1. Admission gate: only repeated, verified, stable procedures enter.
2. Descriptions carry trigger AND exclusion conditions.
3. Layered retrieval: route() returns top-k with reasons, not everything.
4. Retirement: unused / superseded skills are archived, duplicates blocked.
Plus selection eval: route accuracy is measured on real tasks.

Storage: one directory = one vault; one .md file per skill with a small
frontmatter block. Plain text, git-friendly, human-readable. Stdlib only.
"""
import argparse
import json
import math
import os
import re
import sys
from datetime import date, datetime

REQUIRED = ("name", "description", "triggers", "excludes")
MIN_VERIFIED = 2          # admission: verified at least this many times
MIN_DESC_LEN = 12         # description must say something concrete
DUP_THRESHOLD = 0.80      # token-set similarity above this = duplicate
STALE_DAYS = 90           # unused this long -> retirement candidate
EXCLUDE_COVERAGE = 0.8    # fraction of exclusion tokens that must hit
MIN_ROUTE_SCORE = 1.0     # below this, no confident match
AMBIGUITY_GAP = 0.5       # top1-top2 gap below this = ambiguous
TRIGGER_SCORE_CAP = 3.0   # overlapping triggers cannot inflate past this


# ---------- tokenisation (latin words + CJK bigrams) ----------
def tokens(text):
    text = (text or "").lower()
    out = set(re.findall(r"[a-z0-9][a-z0-9_\-]*", text))
    cjk = re.findall(r"[一-鿿]+", text)
    for run in cjk:
        out.update(run)  # unigrams: single-char triggers must be matchable
        for i in range(len(run) - 1):
            out.add(run[i:i + 2])
    return out


def trigger_key(text):
    """Normalize a trigger for dedupe/conflict: strip spaces/punctuation
    first so '审 仓库' and '审仓库' collide."""
    return frozenset(tokens(re.sub(r"[^\w]+", "", text or "", flags=re.UNICODE)))


def similarity(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ---------- skill file format ----------
def parse_skill(text, path=""):
    """Parse frontmatter + body. Frontmatter is `key: value` lines between
    --- fences; list values are comma separated. Raises ValueError."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{path}: missing frontmatter fence")
    meta, i = {}, 1
    while i < len(lines) and lines[i].strip() != "---":
        line = lines[i].strip()
        if line and not line.startswith("#"):
            if ":" not in line:
                raise ValueError(f"{path}: bad frontmatter line: {line!r}")
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
        i += 1
    if i >= len(lines):
        raise ValueError(f"{path}: unterminated frontmatter")
    body = "\n".join(lines[i + 1:]).strip()
    for k in ("triggers", "excludes"):
        meta[k] = [s.strip() for s in meta.get(k, "").split(",") if s.strip()]
    for k in ("verified", "uses"):
        raw = meta.get(k, "0") or "0"
        try:
            meta[k] = int(raw)
        except ValueError:
            raise ValueError(f"{path}: {k} must be an integer, got {raw!r}")
        if meta[k] < 0:
            raise ValueError(f"{path}: {k} must be >= 0")
    if not meta.get("name") or not meta.get("description"):
        raise ValueError(f"{path}: name and description are required")
    meta["status"] = meta.get("status") or "active"
    if meta["status"] not in ("active", "archived", "candidate"):
        raise ValueError(f"{path}: bad status {meta['status']!r}")
    meta.setdefault("last_used", "")
    meta.setdefault("created_at", "")
    meta["body"] = body
    meta["_path"] = path
    return meta


KNOWN_FIELDS = ("name", "description", "triggers", "excludes", "verified",
                "uses", "last_used", "created_at", "status")


def render_skill(meta):
    lines = ["---",
             f"name: {meta['name']}",
             f"description: {meta['description']}",
             f"triggers: {', '.join(meta['triggers'])}",
             f"excludes: {', '.join(meta['excludes'])}",
             f"verified: {meta.get('verified', 0)}",
             f"uses: {meta.get('uses', 0)}",
             f"last_used: {meta.get('last_used', '')}",
             f"created_at: {meta.get('created_at', '')}",
             f"status: {meta.get('status', 'active')}"]
    for k in sorted(meta):
        if k not in KNOWN_FIELDS and k not in ("body", "_path"):
            lines.append(f"{k}: {meta[k]}")
    lines += ["---", "", meta.get("body", "").strip(), ""]
    return "\n".join(lines)


def atomic_write(path, text):
    import secrets
    for _ in range(10):
        tmp = f"{path}.{secrets.token_hex(6)}.tmp"
        try:
            mode = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
            break
        except FileExistsError:
            continue
    else:
        raise OSError("cannot create temp file")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_vault(vault):
    skills, seen = [], set()
    if not os.path.isdir(vault):
        return skills
    for fn in sorted(os.listdir(vault)):
        if not fn.endswith(".md"):
            continue
        p = os.path.join(vault, fn)
        if os.path.islink(p) or not os.path.isfile(p):
            print(f"warning: skipping {p} (symlink or not a file)", file=sys.stderr)
            continue
        try:
            with open(p, encoding="utf-8") as f:
                s = parse_skill(f.read(), p)
        except (ValueError, OSError, UnicodeError) as e:
            print(f"warning: skipping unreadable/non-skill file: {e}", file=sys.stderr)
            continue
        if s["name"] in seen:
            print(f"warning: duplicate skill name {s['name']!r} in {p}, skipping",
                  file=sys.stderr)
            continue
        seen.add(s["name"])
        skills.append(s)
    return skills


def skill_path(vault, name):
    # Keep unicode letters/digits (Chinese names work); strip path dangers.
    safe = re.sub(r"[^\w\-]+", "-", name, flags=re.UNICODE).strip("-").lower()
    if not safe:
        raise ValueError("skill name has no usable characters")
    if len(safe.encode("utf-8")) > 100:
        import hashlib
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
        safe = safe[:60].rstrip("-") + "-" + digest
    return os.path.join(vault, safe + ".md")


# ---------- admission ----------
def admission_errors(meta, existing, force=False):
    errs = []
    for k in REQUIRED:
        if not meta.get(k):
            errs.append(f"missing {k}")
    if len(meta.get("description", "")) < MIN_DESC_LEN:
        errs.append(f"description too vague (<{MIN_DESC_LEN} chars)")
    if not meta.get("triggers"):
        errs.append("no triggers: say when to use it")
    if not meta.get("excludes"):
        errs.append("no excludes: say when NOT to use it")
    if not force and meta.get("verified", 0) < MIN_VERIFIED:
        errs.append(f"verified {meta.get('verified', 0)} < {MIN_VERIFIED}: "
                    "one-off work belongs in memory, not the vault "
                    "(--force to override, recorded in the file)")
    trig_norm = [trigger_key(x) for x in meta.get("triggers", [])]
    if len(trig_norm) != len(set(trig_norm)):
        errs.append("duplicate triggers inside the skill")
    if any(not x for x in trig_norm):
        errs.append("trigger with no usable tokens")
    if not tokens(meta.get("description", "")):
        errs.append("description with no usable tokens")
    try:
        skill_path(".", meta.get("name", ""))
    except ValueError:
        errs.append("skill name has no usable characters")
    if meta.get("status", "active") not in ("active", "archived", "candidate"):
        errs.append(f"status must be active/archived, got {meta.get('status')!r}")
    for k in ("last_used", "created_at"):
        v = meta.get(k, "")
        if v:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                errs.append(f"{k} must be YYYY-MM-DD, got {v!r}")
    blob = meta.get("description", "") + " " + " ".join(meta.get("triggers", []))
    my_triggers = {trigger_key(x) for x in meta.get("triggers", [])}
    for other in existing:
        if other["name"] == meta.get("name"):
            errs.append(f"name already exists: {other['name']}")
            continue
        if other.get("status") == "archived":
            continue  # archived skills do not block replacements
        shared = my_triggers & {trigger_key(x) for x in other["triggers"]}
        if shared:
            errs.append(f"trigger conflict with {other['name']}")
            continue
        oblob = other["description"] + " " + " ".join(other["triggers"])
        sim = max(similarity(blob, oblob),
                  similarity(meta.get("body", ""), other.get("body", "")))
        if sim >= DUP_THRESHOLD:
            errs.append(f"near-duplicate of {other['name']} "
                        f"(similarity {sim:.2f}): merge instead of adding")
    return errs


# ---------- routing ----------
def route(task, skills, top_k=3):
    """Score active skills against a task. Trigger/description token hits
    add, exclusion hits subtract heavily. Returns [(score, skill, reasons)]
    sorted desc, score > 0 only."""
    if top_k <= 0:
        return []
    tt = tokens(task)
    scored = []
    for s in skills:
        if s.get("status") != "active":
            continue
        score, reasons = 0.0, []
        trig_score = 0.0
        for trig in s["triggers"]:
            et = tokens(trig)
            hit = et & tt
            cov = len(hit) / max(1, len(et))
            if cov >= 0.65:
                w = 2.0 * cov * cov  # partial trigger hits count much less
                trig_score += w
                reasons.append(f"trigger '{trig}' +{w:.1f}")
        if trig_score > TRIGGER_SCORE_CAP:
            reasons.append(f"trigger score capped {trig_score:.1f}->{TRIGGER_SCORE_CAP}")
            trig_score = TRIGGER_SCORE_CAP
        score += trig_score
        dh = tokens(s["description"]) & tt
        if dh:
            w = 0.3 * math.sqrt(len(dh))
            score += w
            reasons.append(f"description {sorted(dh)[:4]} +{w:.1f}")
        excluded = False
        for exc in s["excludes"]:
            et = tokens(exc)
            if et and len(et & tt) / len(et) >= EXCLUDE_COVERAGE:
                excluded = True
                reasons.append(f"hard-excluded by '{exc}'")
                break
        if excluded:
            continue
        if score >= MIN_ROUTE_SCORE:
            scored.append((score, s, reasons))
    scored.sort(key=lambda x: (-x[0], -x[1].get("uses", 0),
                               -x[1].get("verified", 0), x[1]["name"]))
    return [(round(sc, 2), s, r) for sc, s, r in scored[:top_k]]


def stale(skills, today=None, days=STALE_DAYS):
    """Retirement candidates. Grace period runs from last_used, or from
    created_at for never-used skills. No dates at all = unknown age,
    not a candidate. Bad dates are data warnings, never auto-archived."""
    today = today or date.today()
    out = []
    for s in skills:
        if s.get("status") != "active":
            continue
        ref = s.get("last_used", "") or s.get("created_at", "")
        if not ref:
            continue
        try:
            d = datetime.strptime(ref, "%Y-%m-%d").date()
        except ValueError:
            print(f"warning: {s['name']} has bad date {ref!r}, not retiring",
                  file=sys.stderr)
            continue
        if (today - d).days >= days:
            why = f"unused {(today - d).days}d" if s.get("last_used") \
                else f"never used, in vault {(today - d).days}d"
            out.append((s, why))
    return out


# ---------- CLI ----------
def cmd_add(args):
    with open(args.file, encoding="utf-8") as f:
        meta = parse_skill(f.read(), args.file)
    os.makedirs(args.vault, exist_ok=True)
    if meta.get("status") != "active" and not args.force:
        print(f"REJECTED: add only accepts active skills, got {meta.get('status')!r} "
              "(use retire/restore for state changes)")
        return 1
    errs = admission_errors(meta, load_vault(args.vault), force=args.force)
    if errs:
        print("REJECTED:")
        for e in errs:
            print(" -", e)
        return 1
    if args.force and meta["verified"] < MIN_VERIFIED:
        meta["status"] = "candidate"  # quarantined: does not route
        meta["body"] += "\n\n<!-- admitted with --force below verified gate -->"
    p = skill_path(args.vault, meta["name"])
    meta.setdefault("created_at", "")
    if not meta["created_at"]:
        meta["created_at"] = date.today().isoformat()
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        print(f"REJECTED: target already exists: {p} (refusing to overwrite)")
        return 1
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(render_skill(meta))
    print(f"added {meta['name']} -> {p}")
    return 0


def cmd_list(args):
    for s in load_vault(args.vault):
        print(f"[{s['status']}] {s['name']}: {s['description']} "
              f"(verified {s['verified']}, uses {s['uses']}, last {s['last_used'] or '-'})")
    return 0


def cmd_route(args):
    hits = route(args.task, load_vault(args.vault), top_k=max(args.top, 2))
    ambiguous = len(hits) > 1 and hits[0][0] - hits[1][0] < AMBIGUITY_GAP - 1e-9
    hits = hits[:args.top]
    if args.json:
        print(json.dumps({"ambiguous": ambiguous,
                          "hits": [{"score": sc, "name": s["name"],
                                    "description": s["description"],
                                    "path": s["_path"], "reasons": r,
                                    "body": s["body"]}
                                   for sc, s, r in hits]},
                         ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("no confident match; do it from scratch, then consider adding one")
        return 0
    if ambiguous:
        print(f"AMBIGUOUS: top two within {AMBIGUITY_GAP}; ask or inspect both")
    for score, s, reasons in hits:
        print(f"{score:5.2f}  {s['name']}: {s['description']}  ({s['_path']})")
        for r in reasons:
            print(f"       {r}")
    return 0


def cmd_show(args):
    for s in load_vault(args.vault):
        if s["name"] == args.name:
            print(render_skill(s))
            return 0
    print(f"not found: {args.name}")
    return 1


def cmd_restore(args):
    skills = load_vault(args.vault)
    for s in skills:
        if s["name"] == args.name:
            others = [o for o in skills if o["name"] != s["name"]]
            probe = dict(s, status="active")
            errs = [e for e in admission_errors(probe, others, force=True)
                    if "already exists" not in e]
            if errs:
                print("REJECTED restore:")
                for e in errs:
                    print(" -", e)
                return 1
            s["status"] = "active"
            s["last_used"] = date.today().isoformat()
            atomic_write(s["_path"], render_skill(s))
            print(f"{s['name']} restored to active")
            return 0
    print(f"not found: {args.name}")
    return 1


def cmd_use(args):
    skills = load_vault(args.vault)
    for s in skills:
        if s["name"] == args.name:
            if s["status"] != "active":
                print(f"{s['name']} is {s['status']}; restore it before use")
                return 1
            s["uses"] += 1
            s["last_used"] = date.today().isoformat()
            atomic_write(s["_path"], render_skill(s))
            print(f"{s['name']} uses={s['uses']} last_used={s['last_used']}")
            return 0
    print(f"not found: {args.name}")
    return 1


def cmd_retire(args):
    if args.days < 0:
        print("--days must be >= 0")
        return 1
    skills = load_vault(args.vault)
    cands = stale(skills, days=args.days)
    if not cands:
        print("no retirement candidates")
        return 0
    for s, why in cands:
        print(f"{s['name']}: {why}")
        if args.apply:
            s["status"] = "archived"
            atomic_write(s["_path"], render_skill(s))
            print(f"  archived {s['name']}")
    if not args.apply:
        print("(dry run; --apply to archive)")
    return 0


def cmd_eval(args):
    with open(args.cases, encoding="utf-8") as f:
        cases = json.load(f)
    if not cases:
        print("no eval cases")
        return 1
    skills = load_vault(args.vault)
    ok = 0
    for c in cases:
        hits = route(c["task"], skills, top_k=1)
        got = hits[0][1]["name"] if hits else None
        good = got == c["expect"]
        ok += good
        print(f"{'OK ' if good else 'MISS'} task={c['task']!r} expect={c['expect']} got={got}")
    print(f"accuracy {ok}/{len(cases)} = {ok / max(1, len(cases)):.0%}")
    return 0 if ok == len(cases) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="skill-vault", description=__doc__)
    ap.add_argument("--vault", default="vault", help="vault directory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("file")
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_add)
    p = sub.add_parser("list"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("route"); p.add_argument("task")
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_route)
    p = sub.add_parser("show"); p.add_argument("name"); p.set_defaults(fn=cmd_show)
    p = sub.add_parser("restore"); p.add_argument("name"); p.set_defaults(fn=cmd_restore)
    p = sub.add_parser("use"); p.add_argument("name"); p.set_defaults(fn=cmd_use)
    p = sub.add_parser("retire"); p.add_argument("--days", type=int, default=STALE_DAYS)
    p.add_argument("--apply", action="store_true"); p.set_defaults(fn=cmd_retire)
    p = sub.add_parser("eval"); p.add_argument("cases"); p.set_defaults(fn=cmd_eval)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
