#!/usr/bin/env python3
"""session-vault: archive, search and restore local AI coding sessions.

Clean-room tool inspired by the idea of keeping agent sessions beyond a
host app's retention window. Zero dependencies, fully offline, no account.

Sessions are JSONL files (one JSON object per line), as written by several
coding agents under e.g. ~/.claude/projects/<project>/<session>.jsonl.
The vault is a plain directory mirroring relative paths plus a manifest
with SHA-256 hashes. Archiving never deletes anything, in either place.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

MANIFEST = "manifest.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_sessions(root: Path):
    if not root.exists():
        return
    for p in sorted(root.rglob("*.jsonl")):
        if p.is_file():
            yield p


def extract_text(obj) -> str:
    """Best-effort plain text from one session record, any common shape."""
    parts = []
    def walk(v):
        if isinstance(v, str):
            parts.append(v)
        elif isinstance(v, list):
            for item in v:
                walk(item)
        elif isinstance(v, dict):
            if v.get("type") in ("text", None) and isinstance(v.get("text"), str):
                parts.append(v["text"])
            for key in ("content", "message", "text", "summary"):
                if key in v and not (key == "text" and isinstance(v.get("text"), str)):
                    walk(v[key])
    if isinstance(obj, dict):
        msg = obj.get("message", obj)
        if isinstance(msg, dict):
            walk(msg.get("content", ""))
            if isinstance(msg.get("text"), str):
                parts.append(msg["text"])
        if isinstance(obj.get("summary"), str):
            parts.append(obj["summary"])
    return " ".join(p.strip() for p in parts if p and p.strip())


def session_info(path: Path, root: Path) -> dict:
    lines = 0
    first_user = ""
    last_ts = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            lines += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                ts = obj.get("timestamp") or obj.get("ts") or ""
                if isinstance(ts, str) and ts > last_ts:
                    last_ts = ts
                if not first_user:
                    role = (obj.get("message") or {}).get("role") or obj.get("role") or obj.get("type")
                    if role == "user":
                        first_user = extract_text(obj)[:120]
    return {
        "session": path.stem,
        "path": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
        "lines": lines,
        "bytes": path.stat().st_size,
        "modified": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
        "last_timestamp": last_ts or None,
        "first_user": first_user,
    }


def load_manifest(vault: Path) -> dict:
    p = vault / MANIFEST
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"version": 1, "files": {}}


def cmd_archive(args) -> int:
    src, vault = Path(args.src).expanduser(), Path(args.vault).expanduser()
    if not src.is_dir():
        print(f"source not found: {src}", file=sys.stderr)
        return 2
    vault.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(vault)
    copied = updated = unchanged = 0
    for p in iter_sessions(src):
        rel = str(p.relative_to(src))
        dest = vault / rel
        digest = sha256(p)
        if dest.exists() and sha256(dest) == digest:
            unchanged += 1
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            existed = dest.exists()
            # Never shrink an archived session: a truncated/rotated source
            # must not overwrite a longer archived copy.
            if existed and dest.stat().st_size > p.stat().st_size and not args.force:
                print(f"skip (archived copy is larger): {rel}")
                unchanged += 1
                continue
            shutil.copy2(p, dest)
            updated += 1 if existed else 0
            copied += 0 if existed else 1
        manifest["files"][rel] = {
            "sha256": sha256(dest),
            "bytes": dest.stat().st_size,
            "archived_at": datetime.now(timezone.utc).isoformat(),
        }
    (vault / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"archived: {copied} new, {updated} updated, {unchanged} unchanged -> {vault}")
    return 0


def cmd_list(args) -> int:
    vault = Path(args.vault).expanduser()
    infos = [session_info(p, vault) for p in iter_sessions(vault)]
    if args.json:
        print(json.dumps(infos, indent=2, ensure_ascii=False))
    else:
        for i in infos:
            print(f"{i['session']}  {i['lines']:>5} lines  {i['modified'][:10]}  {i['first_user']}")
        print(f"{len(infos)} session(s)")
    return 0


def cmd_search(args) -> int:
    vault = Path(args.vault).expanduser()
    query = args.query.lower()
    hits = []
    for p in iter_sessions(vault):
        with open(p, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                text = line
                try:
                    text = extract_text(json.loads(line)) or line
                except json.JSONDecodeError:
                    pass
                idx = text.lower().find(query)
                if idx >= 0:
                    start = max(0, idx - 60)
                    hits.append({
                        "session": p.stem, "path": str(p.relative_to(vault)),
                        "line": n, "snippet": text[start:idx + len(query) + 60].strip(),
                    })
                    if len(hits) >= args.limit:
                        break
        if len(hits) >= args.limit:
            break
    if args.json:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
    else:
        for h in hits:
            print(f"{h['session']} L{h['line']}: ...{h['snippet']}...")
        print(f"{len(hits)} hit(s)")
    return 0 if hits else 1


def cmd_restore(args) -> int:
    vault, dest_root = Path(args.vault).expanduser(), Path(args.to).expanduser()
    matches = [p for p in iter_sessions(vault)
               if p.stem == args.session or str(p.relative_to(vault)) == args.session]
    if not matches:
        print(f"session not in vault: {args.session}", file=sys.stderr)
        return 2
    if len(matches) > 1:
        print("ambiguous, use the relative path:", file=sys.stderr)
        for p in matches:
            print(f"  {p.relative_to(vault)}", file=sys.stderr)
        return 2
    src = matches[0]
    dest = dest_root / src.relative_to(vault)
    if dest.exists() and sha256(dest) == sha256(src):
        print(f"already present and identical: {dest}")
        return 0
    if dest.exists() and not args.force:
        print(f"refusing to overwrite differing file (use --force): {dest}", file=sys.stderr)
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    print(f"restored {src.relative_to(vault)} -> {dest}")
    return 0


def cmd_stats(args) -> int:
    vault = Path(args.vault).expanduser()
    infos = [session_info(p, vault) for p in iter_sessions(vault)]
    out = {
        "sessions": len(infos),
        "total_lines": sum(i["lines"] for i in infos),
        "total_bytes": sum(i["bytes"] for i in infos),
        "projects": len({str(Path(i["path"]).parent) for i in infos}),
    }
    print(json.dumps(out, indent=2) if args.json else
          f"{out['sessions']} sessions, {out['total_lines']} lines, "
          f"{out['total_bytes']} bytes, {out['projects']} project dir(s)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="session-vault", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("archive", help="copy sessions into the vault (never deletes)")
    a.add_argument("--src", default="~/.claude/projects")
    a.add_argument("--vault", default="~/.session-vault")
    a.add_argument("--force", action="store_true", help="allow overwriting a larger archived copy")
    a.set_defaults(fn=cmd_archive)
    for name, fn, help_ in (("list", cmd_list, "list archived sessions"),
                            ("stats", cmd_stats, "vault totals")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--vault", default="~/.session-vault")
        p.add_argument("--json", action="store_true")
        p.set_defaults(fn=fn)
    s = sub.add_parser("search", help="full-text search across archived sessions")
    s.add_argument("query")
    s.add_argument("--vault", default="~/.session-vault")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_search)
    r = sub.add_parser("restore", help="copy one session back so the host app finds it")
    r.add_argument("session", help="session id (file stem) or vault-relative path")
    r.add_argument("--vault", default="~/.session-vault")
    r.add_argument("--to", default="~/.claude/projects")
    r.add_argument("--force", action="store_true")
    r.set_defaults(fn=cmd_restore)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
