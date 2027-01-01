"""Local, read-only Git worktree inventory. No model-controlled file discovery."""

import fnmatch
import os
import re
import subprocess
import zlib
from collections import Counter
from pathlib import Path

from .contracts import DockError
from .db import identity
from .isolation import checked
from .workspace import check_names, guarded, read_file

SKIP_DIRS = {
    ".git",
    ".gitlab-cache",
    ".svn",
    ".hg",
    ".aws",
    ".ssh",
    ".venv",
    ".lab",
    ".runs",
    "node_modules",
    "vendor",
    "target",
    "build",
    "dist",
    "__pycache__",
    ".gemini-task",
    "gemini-work",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "coverage",
    ".next",
}
TEXT_SUFFIXES = frozenset(
    ".py .pyi .js .jsx .mjs .ts .tsx .cjs .go .rs .c .cc .cpp .cxx .h .hpp .java .kt "
    ".kts .cs .fs .swift .m .mm .scala .php .rb .lua .sql .proto .sh .ps1 .bat .cmd .vue "
    ".svelte .dart .r .jl .ex .exs .zig .html .css .scss .less .md .rst .txt .json .jsonl "
    ".yml .yaml .toml .ini .cfg .xml .gradle .cmake .graphql .tf .dockerfile .properties".split()
)
DENY = re.compile(
    r"(?:^|[._-])(?:credentials?|secrets?|private[-_]?key|service[-_]?account|passwords?|"
    r"id_rsa|id_ed25519|tokens?|\.?npmrc)(?:[._-]|$)",
    re.I,
)
SENSITIVE = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{30,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}\b|AIza[A-Za-z0-9_-]{35}|sk-[A-Za-z0-9_-]{32,}"
    rb"|(?i:[\"']?(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)[\"']?"
    rb"\s*[:=]\s*[\"'][^\s\"']{8,}[\"'])"
)
DEFINITION = re.compile(
    r"(?m)^[ \t]*(?:(?:export|public|private|static|async|pub|abstract|default)[ \t]+)*"
    r"(?:def|class|function|interface|enum|type|const|struct|fn|func|trait)[ \t]+([^\W\d]\w*)"
)
WORD = re.compile(r"\b[^\W\d]\w{1,99}\b")
INDEX_CHARS = 256 * 1024
SAMPLE_CACHE_BYTES = 8 * 1024 * 1024


def git(root, *args, data=None, error="GIT_FAILED", isolated=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
    )
    if isolated:
        env.update(
            GIT_CEILING_DIRECTORIES=str(root.parent),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-pager",
                "-c",
                "core.fsmonitor=",
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "submodule.recurse=false",
                "-C",
                str(root),
                *args,
            ],
            input=data if data is not None else b"",
            env=env,
            capture_output=True,
            timeout=90,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.stdout.decode("utf-8")
    except (subprocess.SubprocessError, OSError, UnicodeError):
        raise DockError(error) from None


def revision(root):
    if Path(git(root, "rev-parse", "--show-toplevel").rstrip("\r\n")) != root:
        raise DockError("REPO_ROOT_REQUIRED")
    return git(root, "rev-parse", "--verify", "HEAD").strip()


def disabled_filters(root):
    """Even a name-only worktree diff may invoke configured clean/process filters."""
    keys = git(root, "config", "--name-only", "--list", "-z").split("\0")
    names = {
        match[1]
        for k in keys
        if (
            match := re.fullmatch(
                r"filter\.(.*)\.(?:process|clean|required)", k, re.IGNORECASE | re.DOTALL
            )
        )
    }
    options = []
    for name in sorted(names):
        if not name or any(c in name for c in "\r\n="):
            raise DockError("UNSUPPORTED_GIT_FILTER")
        for suffix in ("process=", "clean=", "required=false"):
            options.extend(["-c", f"filter.{name}.{suffix}"])
    return options


def inventory(root):
    entries = {}
    for entry in git(root, "ls-files", "--cached", "--stage", "-z").split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, _, stage = meta.split()
        if stage != "0":
            raise DockError("UNMERGED_INDEX")
        entries[path] = mode
    # Includes deletions staged relative to HEAD even when absent from ls-files.
    flags = (
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--ignore-submodules=all",
        "--name-only",
        "-z",
    )
    safe = disabled_filters(root)
    staged = set(git(root, *safe, "diff", "--cached", *flags, "HEAD", "--").split("\0")) - {""}
    unstaged = set(git(root, *safe, "diff", *flags, "--").split("\0")) - {""}
    return entries, staged, unstaged


def exclusion(path):
    parts = path.casefold().split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return "generated"
    leaf = parts[-1]
    if any(p.startswith(".env") or DENY.search(p) for p in parts):
        return "sensitive"
    if leaf.endswith((".min.js", ".min.css", ".map", ".lock")) or leaf in {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
    }:
        return "generated"
    if Path(leaf).suffix not in TEXT_SUFFIXES and leaf not in {
        "dockerfile",
        "makefile",
        "rakefile",
        "jenkinsfile",
        "cmakelists.txt",
    }:
        return "unsupported"
    return None


def read_source(root, rel):
    data, sig = read_file(guarded(root, rel))
    if b"\x00" in data or data.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise DockError("BINARY_OR_LFS")
    if SENSITIVE.search(data):
        raise DockError("SENSITIVE_CONTENT")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise DockError("NOT_UTF8") from None
    return text, sig[-1], len(data)


def _ranked(root, files, seeds, cache):
    """Direct, lexical evidence only. Never claim transitive semantic coverage."""
    definitions, references, tests = set(), set(), set()
    for name, (defs, words) in seeds.items():
        stem = Path(name).stem
        definitions.update(defs)
        if len(stem) > 2 and stem not in {"index", "__init__", "main"}:
            definitions.add(stem)
        references.update(words)
        tests.update({f"test_{stem}", f"{stem}_test", f"{stem}.test", f"{stem}.spec"})
    hits = []
    for name, spec in files.items():
        if name in seeds:
            continue
        # Retain tokens for the seeds only. A miss costs one verified local re-read.
        if name in cache:
            sample = zlib.decompress(cache.pop(name)).decode()
        else:
            try:
                data, sig = read_file(guarded(root, name))
            except (OSError, DockError):
                raise DockError("SOURCE_CHANGED") from None
            if sig[-1] != spec["sha256"]:
                raise DockError("SOURCE_CHANGED")
            sample = data.decode()[:INDEX_CHARS]
        test = Path(name).stem in tests
        uses = len(definitions.intersection(WORD.findall(sample)))
        defines = len(references.intersection(DEFINITION.findall(sample)))
        score = 8 * test + 3 * uses + 2 * defines
        if score:
            hits.append((-score, name, "test" if test else "reference" if uses else "definition"))
    return sorted(hits)


def select(
    root, *, include=(), extra=(), focus=(), symbols=(), changed=False, limit=64, only_extra=False
):
    root = checked(root)
    head, root_id = revision(root), identity(root)
    tracked, staged, unstaged = inventory(root)
    if not 1 <= limit <= 10000:
        raise DockError("INVALID_LIMIT")
    for names in (extra, focus):
        check_names(names)
    if any(not sym.isidentifier() for sym in symbols):
        raise DockError("INVALID_SYMBOL")
    extra = set(extra)
    symbols = set(symbols)
    explicit = extra | set(focus)
    if not set(focus) <= tracked.keys() | set(extra):
        raise DockError("FOCUS_NOT_INCLUDED")
    focused = bool(focus or symbols or changed)
    files, seeds, reasons, found = {}, {}, {}, set()
    cache = {}
    available = SAMPLE_CACHE_BYTES
    skipped = Counter()
    missing = staged - tracked.keys()
    paths = sorted(tracked.keys() | set(extra))
    check_names(paths)
    for name in paths:
        if name not in extra and (
            only_extra or (include and not any(fnmatch.fnmatchcase(name, p) for p in include))
        ):
            if name in explicit:
                raise DockError("FOCUS_NOT_INCLUDED")
            skipped["outside_scope"] += 1
            continue
        reason = exclusion(name)
        if tracked.get(name, "100644") not in {"100644", "100755"}:
            reason = "link_or_submodule"
        if reason is None:
            try:
                text, checksum, size = read_source(root, name)
            except FileNotFoundError:
                missing.add(name)
                reason = "missing"
            except DockError as exc:
                if exc.code not in {
                    "FILE_TOO_LARGE",
                    "UNSAFE_LINK",
                    "BINARY_OR_LFS",
                    "NOT_UTF8",
                    "SENSITIVE_CONTENT",
                }:
                    raise
                reason = exc.code
        if reason:
            if name in explicit:
                raise DockError("SOURCE_EXCLUDED", category=reason)
            skipped[reason] += 1
            continue
        files[name] = {
            "sha256": checksum,
            "bytes": size,
            "staged": name in staged,
            "unstaged": name in unstaged,
            "extra": name not in tracked,
        }
        if not focused:
            reasons[name] = "scope"
            continue
        sample = text[:INDEX_CHARS]
        hits = symbols.intersection(DEFINITION.findall(sample)) if symbols else set()
        found.update(hits)
        if name in explicit:
            reasons[name] = "explicit"
        elif hits:
            reasons[name] = "symbol"
        elif changed and (name in staged or name in unstaged):
            reasons[name] = "changed"
        if name in reasons:
            if len(reasons) <= limit:
                seeds[name] = (set(DEFINITION.findall(sample)), set(WORD.findall(sample)))
        elif available > 0:
            compressed = zlib.compress(sample.encode(), level=1)
            if len(compressed) <= available:
                cache[name] = compressed
                available -= len(compressed)
            else:
                available = 0
    if set(symbols) - found:
        raise DockError("SYMBOL_NOT_FOUND", count=len(set(symbols) - found))
    if not reasons:
        raise DockError("EMPTY_SELECTION", skipped=dict(skipped), deleted=len(missing))
    if focused:
        if len(reasons) > limit:
            raise DockError("FOCUS_OVER_BUDGET", required=len(reasons))
        if len(reasons) < limit:
            related = _ranked(root, files, seeds, cache)
            for _, name, why in related[: limit - len(reasons)]:
                reasons[name] = why
    chosen = {p: dict(files[p], reason=why) for p, why in reasons.items()}
    if revision(root) != head or identity(root) != root_id:
        raise DockError("SOURCE_CHANGED")
    return {
        "root": str(root),
        "root_id": root_id,
        "head": head,
        "files": chosen,
        "coverage": {
            "mode": "focused" if focused else "scope",
            "tracked": len(tracked),
            "eligible": len(files),
            "selected": len(chosen),
            "omitted": len(files) - len(chosen),
            "bytes": sum(f["bytes"] for f in chosen.values()),
            "skipped": dict(skipped),
            "deleted": sorted(missing),
        },
    }


def check_source(source, names=None):
    root = checked(Path(source["root"]))
    if identity(root) != source["root_id"] or revision(root) != source["head"]:
        raise DockError("SOURCE_CHANGED")
    names = source["files"] if names is None else tuple(names)
    check_names(names)
    for name in names:
        spec = source["files"].get(name)
        if not spec or exclusion(name):
            raise DockError("SOURCE_CHANGED")
        try:
            _, sig = read_file(guarded(root, name))
        except (OSError, DockError):
            raise DockError("SOURCE_CHANGED") from None
        if sig[-1] != spec["sha256"]:
            raise DockError("SOURCE_CHANGED")
    return root
