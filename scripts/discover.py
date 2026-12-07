#!/usr/bin/env python3
"""Discover new plugin Releases and prepare candidate registrations.

Read-only discovery (default / --dry-run) never writes to the repository and
never opens a PR or issue: it only reports what a candidate PR would contain.

With --write, for each newly discovered Release it updates the registration
file on a branch named ``discover/<plugin-id>-<version>`` and opens (or
updates) a candidate PR against ``main`` using the ``gh`` CLI. The token used
for the API calls and for ``gh`` must be a limited GitHub App installation
token (see discover.yml); a default ``GITHUB_TOKEN`` must NOT be used to open
PRs, because PRs opened with it do not trigger the required pull_request
checks on ``main``.

Rules (registry contract, total revision plan section 2.1):
- Skip draft Releases. Pre-releases are discovered; their SemVer suffix must
  match the registration ``prerelease`` flag (checked by
  ``check_registration.py`` on the candidate PR).
- Skip tags whose version is not strict SemVer or contains ``+build``.
- A version already registered on ``main`` is not re-discovered. If the same
  tag now points at a different Release ID / commit, or a registered asset's
  SHA-256 no longer matches the Release, that is a repack: refuse to
  overwrite and open an issue alert instead.
- For a new version, download ``release-assets.json`` and every listed ZIP
  from the Release, compute the real size and SHA-256, and validate the
  package manifest inside the ZIP (id / version / mode / type must match the
  registration). The candidate entry is built only from those verified
  values, never from a hand-written claim.
- ``release-assets.json`` supports both formats: the old top-level array
  (fields ``min/max_service_version``) and the plugin spec V1 object
  (``{schema_version: 1, artifacts: [...]}``, fields
  ``min/max_nas_version``, empty string = unbounded). Missing bounds in
  either format mean unbounded, matching ``verify_release.py``.
- ``os=any`` must not pair with a concrete ``arch``; ``mode=managed``
  artifacts must name a concrete ``os``. These are re-checked by
  ``check_registration.py`` on the candidate PR.

Usage:
  python3 scripts/discover.py [--dry-run] [--write] [--token-env VAR]
      [--repo-root DIR] [--branch-prefix discover]
  GH_TOKEN (or the --token-env variable) supplies the API token. In
  --dry-run mode a token is optional for public repositories.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("PyYAML is required: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from check_registration import check_file as check_registration_file
from tuf_publish import _skip_yaml_node

_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(
    rf"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    rf"(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?\Z",
    re.ASCII,
)
SHA256 = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)
API = "https://api.github.com"
API_TIMEOUT = 60
DOWNLOAD_TIMEOUT = 180
REGISTRY_DIRNAME = "registry/plugins"


class GitHub:
    def __init__(self, token: str | None):
        self.token = token

    def request(self, path: str, *, accept: str | None = None):
        req = urllib.request.Request(API + path)
        req.add_header("Accept", accept or "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=API_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"GitHub API {path} -> HTTP {e.code}: {body}") from e

    def download(self, url: str) -> bytes:
        req = urllib.request.Request(url)
        req.add_header("Accept", "application/octet-stream")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"download {url} -> HTTP {e.code}") from e

    def releases(self, repo: str) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            batch = self.request(
                f"/repos/{repo}/releases?per_page=100&page={page}")
            if not isinstance(batch, list):
                raise RuntimeError(f"unexpected releases response for {repo}")
            out.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return out

    def commit_sha_for_tag(self, repo: str, tag: str) -> str:
        ref = self.request(f"/repos/{repo}/git/ref/tags/{tag}")
        obj = ref.get("object", {})
        if obj.get("type") == "commit":
            return obj["sha"]
        if obj.get("type") == "tag":
            tag_obj = self.request(f"/repos/{repo}/git/tags/{obj['sha']}")
            return tag_obj["object"]["sha"]
        raise RuntimeError(f"tag {tag} in {repo} points at {obj.get('type')}")


def parse_assets_doc(raw: dict | list) -> list[dict]:
    """Normalise release-assets.json to registration field names."""
    if isinstance(raw, list):
        records = raw
        field_map = {"min_service_version": "min_service_version",
                     "max_service_version": "max_service_version"}
    elif isinstance(raw, dict):
        if raw.get("schema_version") != 1:
            raise RuntimeError("release-assets.json: schema_version must be 1")
        records = raw.get("artifacts")
        if not isinstance(records, list):
            raise RuntimeError("release-assets.json: artifacts must be a list")
        field_map = {"min_service_version": "min_nas_version",
                     "max_service_version": "max_nas_version"}
    else:
        raise RuntimeError("release-assets.json: top level must be array or object")
    out = []
    for rec in records:
        if not isinstance(rec, dict) or not rec.get("file"):
            raise RuntimeError(f"release-assets.json: invalid entry: {rec!r}")
        entry = {"file": rec["file"], "os": rec.get("os"), "arch": rec.get("arch")}
        for reg_field, src in field_map.items():
            val = rec.get(src)
            if val is None and src != reg_field:
                val = rec.get(reg_field)
            entry[reg_field] = val if val not in ("", None) else None
        out.append(entry)
    return out


def validate_package_zip(data: bytes, *, plugin_id: str, version: str,
                         reg_type: str | None = None,
                         reg_name: str | None = None) -> dict:
    """Check the registration ZIP's manifest (optionally against reg_type/reg_name)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise RuntimeError("package ZIP: manifest.json missing at ZIP root")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    problems = []
    if manifest.get("id") != plugin_id:
        problems.append(f"manifest id {manifest.get('id')!r} != {plugin_id!r}")
    if str(manifest.get("version")) != version:
        problems.append(
            f"manifest version {manifest.get('version')!r} != {version!r}")
    if manifest.get("mode") not in ("managed", "external"):
        problems.append(f"manifest mode {manifest.get('mode')!r} is invalid")
    if reg_type is not None and manifest.get("type") != reg_type:
        problems.append(f"manifest type {manifest.get('type')!r} != {reg_type!r}")
    if reg_name is not None and str(manifest.get("name") or "").strip() != reg_name:
        problems.append(f"manifest name {manifest.get('name')!r} != {reg_name!r}")
    if manifest.get("schema_version") != 1:
        problems.append("manifest schema_version must be 1")
    if problems:
        raise RuntimeError("package ZIP manifest mismatch: " + "; ".join(problems))
    return manifest


def render_version_block(entry: dict) -> str:
    """Render one versions: entry as YAML text (inserted before revocations:)."""
    lines = [
        f"  - version: \"{entry['version']}\"",
        f"    tag: {entry['tag']}",
        f"    mode: {entry['mode']}",
        f"    commit_sha: \"{entry['commit_sha']}\"",
        f"    release_id: {entry['release_id']}",
        f"    prerelease: {'true' if entry['prerelease'] else 'false'}",
        "    approved: false",
        "    assets:",
    ]
    for a in entry["assets"]:
        lo = f"\"{a['min_service_version']}\"" if a.get("min_service_version") else ""
        hi = f"\"{a['max_service_version']}\"" if a.get("max_service_version") else ""
        lines += [
            f"      - file: {a['file']}",
            f"        asset_id: {a['asset_id']}",
            f"        download_url: \"{a['download_url']}\"",
            f"        sha256: \"{a['sha256']}\"",
            f"        size: {a['size']}",
            f"        os: {a['os']}",
            f"        arch: {a['arch']}",
            f"        min_service_version: {lo}",
            f"        max_service_version: {hi}",
        ]
    return "\n".join(lines) + "\n"


def _render_flow_item(block: str) -> str:
    parsed_block = yaml.safe_load(block)
    if (
        not isinstance(parsed_block, list)
        or len(parsed_block) != 1
        or not isinstance(parsed_block[0], dict)
    ):
        raise RuntimeError("rendered version block is not a single version mapping")
    return yaml.safe_dump(
        parsed_block[0],
        default_flow_style=True,
        sort_keys=False,
        allow_unicode=True,
        width=10000,
    ).strip()


def _reindent_block(block: str, target_col: int, eol: str) -> str:
    if target_col == 2:
        return block
    out = []
    for line in block.split(eol):
        if not line:
            out.append(line)
        elif target_col < 2:
            strip_n = 2 - target_col
            out.append(line[strip_n:] if line.startswith(" " * strip_n) else line.lstrip(" "))
        else:
            out.append((" " * (target_col - 2)) + line)
    return eol.join(out)


def insert_version_block(text: str, block: str) -> str:
    """Insert a versions: entry according to YAML structure, preserving comments.

    Supports block-style ``versions:`` (at any indentation column), empty/null
    ``versions:`` / ``versions: null``, empty flow ``versions: []`` (kept flow
    inside a top-level flow mapping, or converted to block style otherwise), and
    non-empty flow ``versions: [{...}]``.
    """
    orig_doc = yaml.safe_load(text) or {}
    if not isinstance(orig_doc, dict):
        raise RuntimeError("registration file top level must be a mapping")
    orig_versions = orig_doc.get("versions") or []
    if not isinstance(orig_versions, list):
        raise RuntimeError("registration file versions must be a list")

    events = list(yaml.parse(text))
    tokens = list(yaml.scan(text))

    i = 0
    while i < len(events) and isinstance(
        events[i], (yaml.StreamStartEvent, yaml.DocumentStartEvent)
    ):
        i += 1
    if i >= len(events) or not isinstance(events[i], yaml.MappingStartEvent):
        raise RuntimeError("registration file top level must be a direct YAML mapping")

    root_flow_style = bool(events[i].flow_style)
    i += 1
    ver_start = ver_end = None
    while i < len(events) and not isinstance(events[i], yaml.MappingEndEvent):
        k_ev, _k_end, val_idx = _skip_yaml_node(events, i)
        v_ev, v_end, after_val = _skip_yaml_node(events, val_idx)
        if isinstance(k_ev, yaml.ScalarEvent) and k_ev.value == "versions":
            ver_start, ver_end = v_ev, v_end
            break
        i = after_val

    if ver_start is None or ver_end is None:
        raise RuntimeError("registration file is missing a top-level versions key")

    eol = "\r\n" if "\r\n" in text else "\n"
    norm_block = block.replace("\r\n", "\n").replace("\n", eol)
    if not norm_block.endswith(eol):
        norm_block += eol

    if isinstance(ver_start, yaml.ScalarEvent) and orig_doc.get("versions") is None:
        s_idx = ver_start.start_mark.index
        e_idx = ver_end.end_mark.index
        if root_flow_style:
            flow_item = _render_flow_item(block)
            prefix = " " if s_idx > 0 and text[s_idx - 1] not in (" ", "\t", "\n", "\r") else ""
            new_text = text[:s_idx] + f"{prefix}[{flow_item}]" + text[e_idx:]
        else:
            # Strip explicit null scalar (e.g. `versions: null` / `versions: ~`)
            # while keeping any inline comment on the `versions:` line.
            if e_idx > s_idx:
                while s_idx > 0 and text[s_idx - 1] in (" ", "\t"):
                    s_idx -= 1
                cleaned = text[:s_idx] + text[e_idx:]
            else:
                cleaned = text
            nl_idx = cleaned.find("\n", s_idx)
            if nl_idx >= 0:
                new_text = cleaned[:nl_idx + 1] + norm_block + cleaned[nl_idx + 1:]
            else:
                new_text = cleaned + eol + norm_block
    elif isinstance(ver_start, yaml.SequenceStartEvent) and ver_start.flow_style:
        end_tok_idx = None
        for idx, tok in enumerate(tokens):
            if (
                isinstance(tok, yaml.FlowSequenceEndToken)
                and tok.start_mark.index == ver_end.start_mark.index
                and tok.end_mark.index == ver_end.end_mark.index
            ):
                end_tok_idx = idx
                break
        if end_tok_idx is None or end_tok_idx == 0:
            raise RuntimeError("flow-style versions list is missing its closing ']'")
        close_idx = tokens[end_tok_idx].start_mark.index
        prev_tok = tokens[end_tok_idx - 1]
        if isinstance(prev_tok, yaml.FlowSequenceStartToken):
            if root_flow_style:
                flow_item = _render_flow_item(block)
                new_text = text[:close_idx] + flow_item + text[close_idx:]
            else:
                # Empty flow list (e.g. `versions: []` or `versions: [ ] # comment`):
                # remove `[]` and append the block entry on the following line.
                s_idx = ver_start.start_mark.index
                e_idx = ver_end.end_mark.index
                while s_idx > 0 and text[s_idx - 1] in (" ", "\t"):
                    s_idx -= 1
                without_brackets = text[:s_idx] + text[e_idx:]
                nl_idx = without_brackets.find("\n", s_idx)
                if nl_idx >= 0:
                    new_text = (
                        without_brackets[:nl_idx + 1]
                        + norm_block
                        + without_brackets[nl_idx + 1:]
                    )
                else:
                    new_text = without_brackets + eol + norm_block
        else:
            flow_item = _render_flow_item(block)
            ins = f" {flow_item}" if isinstance(prev_tok, yaml.FlowEntryToken) else f", {flow_item}"
            new_text = text[:close_idx] + ins + text[close_idx:]
    elif isinstance(ver_start, yaml.SequenceStartEvent):
        dash_col = ver_start.start_mark.column
        aligned_block = _reindent_block(norm_block, dash_col, eol)
        seq_tokens = [
            tok for tok in tokens
            if tok.start_mark.index >= ver_start.start_mark.index
            and tok.end_mark.index <= ver_end.end_mark.index
            and tok.end_mark.index > tok.start_mark.index
        ]
        if not seq_tokens:
            nl_idx = text.find("\n", ver_start.start_mark.index)
        else:
            nl_idx = text.find("\n", seq_tokens[-1].end_mark.index)
        if nl_idx >= 0:
            new_text = text[:nl_idx + 1] + aligned_block + text[nl_idx + 1:]
        else:
            new_text = text + eol + aligned_block
    else:
        raise RuntimeError(
            "versions must be a directly declared YAML sequence (aliases are not supported)"
        )

    try:
        new_doc = yaml.safe_load(new_text)
    except Exception as e:
        raise RuntimeError(f"generated registration YAML failed to parse: {e}") from e
    if not isinstance(new_doc, dict) or not isinstance(new_doc.get("versions"), list):
        raise RuntimeError("generated registration YAML has invalid versions structure")
    if len(new_doc["versions"]) != len(orig_versions) + 1:
        raise RuntimeError(
            f"generated registration versions count mismatch: "
            f"{len(orig_versions)} -> {len(new_doc['versions'])}"
        )
    return new_text


def _read_revisions_from_text(text: str, label: str) -> tuple[int, int]:
    doc = yaml.safe_load(text) or {}
    if not isinstance(doc, dict):
        raise RuntimeError(f"{label}: top-level must be a mapping")
    cat = doc.get("catalog_revision")
    rev = doc.get("revocations_revision")
    if not (isinstance(cat, int) and not isinstance(cat, bool) and cat >= 1):
        raise RuntimeError(
            f"{label}: catalog_revision must be a positive int (got {cat!r})"
        )
    if not (isinstance(rev, int) and not isinstance(rev, bool) and rev >= 1):
        raise RuntimeError(
            f"{label}: revocations_revision must be a positive int (got {rev!r})"
        )
    return cat, rev


def _read_git_revisions(repo_root: Path, git_ref: str) -> tuple[int, int] | None:
    ls_proc = run(
        ["git", "ls-tree", "-z", "--name-only", git_ref, "--", "registry/revision.yaml"],
        cwd=repo_root,
    )
    if not ls_proc.stdout.strip("\0"):
        return None
    show_proc = run(["git", "show", f"{git_ref}:registry/revision.yaml"], cwd=repo_root)
    return _read_revisions_from_text(
        show_proc.stdout, f"{git_ref}:registry/revision.yaml"
    )


def _set_revision_field(revision_path: Path, field: str, value: int) -> None:
    text = revision_path.read_text(encoding="utf-8")
    pat = re.compile(
        rf"^(\s*{re.escape(field)}:\s*)([0-9]+)(\s*(?:#.*)?)$", re.M | re.ASCII
    )
    new_text, n = pat.subn(lambda m: f"{m.group(1)}{value}{m.group(3)}", text, count=1)
    if n == 0:
        raise RuntimeError(f"{revision_path}: missing {field} field")
    revision_path.write_text(new_text, encoding="utf-8")


def _check_worktree_revision(wt_path: Path, base_ref: str = "origin/main") -> tuple[bool, str]:
    script = Path(__file__).resolve().parent / "check_revision.py"
    proc = run(
        [sys.executable, str(script), "--base-ref", base_ref],
        cwd=wt_path,
        check=False,
    )
    msg = (proc.stderr or proc.stdout).strip()
    return proc.returncode == 0, msg


def _check_manifests_against_registration(
    manifests: list[tuple[str, dict]], target_doc: dict, label: str
) -> list[str]:
    """Re-verify downloaded package manifests' type/name against ``target_doc``."""
    target_type = target_doc.get("type")
    target_name = target_doc.get("name")
    problems: list[str] = []
    for fname, manifest in manifests:
        if manifest.get("type") != target_type:
            problems.append(
                f"{fname}: manifest type {manifest.get('type')!r} != {label} type {target_type!r}"
            )
        if str(manifest.get("name") or "").strip() != target_name:
            problems.append(
                f"{fname}: manifest name {manifest.get('name')!r} != {label} name {target_name!r}"
            )
    return problems


def bump_catalog_revision(revision_path: Path, *, min_value: int | None = None) -> bool:
    """Increment catalog_revision in registry/revision.yaml while preserving comments."""
    if not revision_path.exists():
        return False
    text = revision_path.read_text(encoding="utf-8")
    pat = re.compile(r"^(\s*catalog_revision:\s*)([0-9]+)(\s*(?:#.*)?)$", re.M | re.ASCII)

    def _repl(m: re.Match[str]) -> str:
        nxt = int(m.group(2)) + 1
        if min_value is not None and nxt < min_value:
            nxt = min_value
        return f"{m.group(1)}{nxt}{m.group(3)}"

    new_text, n = pat.subn(_repl, text, count=1)
    if n == 0:
        raise RuntimeError(f"{revision_path}: missing catalog_revision field")
    revision_path.write_text(new_text, encoding="utf-8")
    return True


def _norm_asset_for_compare(a: dict) -> tuple:
    return (
        a.get("file"),
        a.get("asset_id"),
        a.get("download_url"),
        a.get("sha256"),
        a.get("size"),
        a.get("os"),
        a.get("arch"),
        None if a.get("min_service_version") in (None, "") else str(a.get("min_service_version")),
        None if a.get("max_service_version") in (None, "") else str(a.get("max_service_version")),
    )


def _candidate_version_mismatches(branch_v: dict, entry: dict) -> list[str]:
    diffs: list[str] = []
    for field in ("tag", "mode", "commit_sha", "release_id"):
        if branch_v.get(field) != entry.get(field):
            diffs.append(f"{field}: branch={branch_v.get(field)!r} vs release={entry.get(field)!r}")
    if bool(branch_v.get("prerelease")) != bool(entry.get("prerelease")):
        diffs.append(
            f"prerelease: branch={bool(branch_v.get('prerelease'))!r} vs release={bool(entry.get('prerelease'))!r}"
        )
    branch_assets = sorted(
        _norm_asset_for_compare(a) for a in (branch_v.get("assets") or []) if isinstance(a, dict)
    )
    entry_assets = sorted(
        _norm_asset_for_compare(a) for a in (entry.get("assets") or []) if isinstance(a, dict)
    )
    if branch_assets != entry_assets:
        diffs.append("assets differ from candidate branch")
    return diffs


def _candidate_only_added_version(
    base_doc: dict | None, branch_doc: dict, version: str
) -> bool:
    """Return True iff branch_doc differs from base_doc solely by adding ``version``."""
    if not isinstance(base_doc, dict) or not isinstance(branch_doc, dict):
        return False
    base_other = {k: v for k, v in base_doc.items() if k != "versions"}
    branch_other = {k: v for k, v in branch_doc.items() if k != "versions"}
    if base_other != branch_other:
        return False
    base_versions = base_doc.get("versions") or []
    branch_versions = branch_doc.get("versions") or []
    if not isinstance(base_versions, list) or not isinstance(branch_versions, list):
        return False
    remaining = [
        v for v in branch_versions
        if not (isinstance(v, dict) and str(v.get("version")) == version)
    ]
    return len(branch_versions) == len(base_versions) + 1 and remaining == base_versions


def _candidate_needs_refresh(
    repo_root: Path,
    branch: str,
    main_revs: tuple[int, int] | None,
    branch_bumped_rev: bool = False,
) -> bool:
    """Return True if merging origin/main with origin/<branch> conflicts or has stale revisions."""
    merge_check = run(
        ["git", "merge-tree", "--write-tree", "origin/main", f"origin/{branch}"],
        cwd=repo_root,
        check=False,
    )
    if merge_check.returncode != 0:
        return True
    if main_revs is None:
        return False
    lines = merge_check.stdout.splitlines()
    if not lines or not lines[0].strip():
        return True
    merged_tree = lines[0].strip()
    merged_revs = _read_git_revisions(repo_root, merged_tree)
    if merged_revs is None:
        return True
    merged_cat_rev, merged_rev_rev = merged_revs
    main_cat_rev, main_rev_rev = main_revs
    if merged_cat_rev <= main_cat_rev:
        return True
    if merged_rev_rev < main_rev_rev:
        return True
    if branch_bumped_rev and merged_rev_rev <= main_rev_rev:
        return True
    return False


def _find_plugin_in_git_ref(
    repo_root: Path, git_ref: str, plugin_id: str
) -> tuple[Path | None, dict | None]:
    """Locate a plugin's registration file in ``git_ref`` by ``plugin_id``."""
    ls_proc = run(
        ["git", "ls-tree", "-z", "--name-only", git_ref, "--", f"{REGISTRY_DIRNAME}/"],
        cwd=repo_root,
    )
    for gpath in sorted(p for p in ls_proc.stdout.split("\0") if p):
        if not gpath.endswith(".yaml"):
            continue
        if Path(gpath).name.startswith("_"):
            continue
        show_proc = run(["git", "show", f"{git_ref}:{gpath}"], cwd=repo_root)
        doc = yaml.safe_load(show_proc.stdout) or {}
        if isinstance(doc, dict) and doc.get("plugin_id") == plugin_id:
            return Path(gpath), doc
    return None, None


def _find_plugin_in_worktree(
    wt_path: Path, plugin_id: str
) -> tuple[Path | None, dict | None]:
    """Locate a plugin's registration file inside a worktree by ``plugin_id``."""
    reg_dir = wt_path / REGISTRY_DIRNAME
    if not reg_dir.is_dir():
        return None, None
    for fpath in sorted(reg_dir.glob("*.yaml")):
        if fpath.name.startswith("_"):
            continue
        doc = yaml.safe_load(fpath.read_text(encoding="utf-8")) or {}
        if isinstance(doc, dict) and doc.get("plugin_id") == plugin_id:
            return fpath.relative_to(wt_path), doc
    return None, None


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = True):
    result = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8"
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"{' '.join(cmd)} failed ({result.returncode}): "
            f"{result.stdout.strip()} {result.stderr.strip()}")
    return result


def discover_plugin(gh: GitHub, reg_path: Path, *, dry_run: bool,
                    write: bool, branch_prefix: str) -> list[str]:
    data = yaml.safe_load(reg_path.read_text(encoding="utf-8")) or {}
    plugin_id = data.get("plugin_id")
    repo = data.get("repo")
    reg_type = data.get("type")
    reg_name = data.get("name")
    if not plugin_id or not repo:
        print(f"SKIP {reg_path}: missing plugin_id/repo")
        return []
    registered = {str(v.get("version")): v for v in data.get("versions") or []}
    notes: list[str] = []
    for rel in gh.releases(repo):
        if rel.get("draft"):
            continue
        tag = rel.get("tag_name", "")
        if not tag.startswith("v"):
            print(f"SKIP {repo} {tag}: tag does not start with 'v'")
            continue
        version = tag[1:]
        m = SEMVER.fullmatch(version)
        if not m:
            print(f"SKIP {repo} {tag}: version is not strict SemVer or has +build")
            continue
        try:
            _discover_release(
                gh, reg_path, plugin_id=plugin_id, repo=repo,
                reg_type=reg_type, reg_name=reg_name, registered=registered,
                rel=rel, tag=tag, version=version, prerelease_suffix=bool(m.group(4)),
                dry_run=dry_run, write=write, branch_prefix=branch_prefix,
                notes=notes,
            )
        except Exception as e:
            err_msg = f"ERROR {plugin_id} {version}: {e}"
            print(err_msg, file=sys.stderr)
            notes.append(err_msg)
    return notes


def _discover_release(
    gh: GitHub, reg_path: Path, *, plugin_id: str, repo: str,
    reg_type: str | None, reg_name: str | None, registered: dict[str, dict],
    rel: dict, tag: str, version: str, prerelease_suffix: bool,
    dry_run: bool, write: bool, branch_prefix: str, notes: list[str],
) -> None:
    if version in registered:
        reg = registered[version]
        reasons = []
        if reg.get("release_id") != rel.get("id") or reg.get("tag") != tag:
            reasons.append(
                f"release_id={reg.get('release_id')!r}/tag={reg.get('tag')!r} "
                f"vs GitHub release_id={rel.get('id')!r}/tag={tag!r}"
            )
        else:
            cur_commit = gh.commit_sha_for_tag(repo, tag)
            if reg.get("commit_sha") != cur_commit:
                reasons.append(
                    f"commit_sha {reg.get('commit_sha')!r} != {cur_commit!r}"
                )
            rel_assets = {
                a.get("name"): a for a in (rel.get("assets") or []) if isinstance(a, dict)
            }
            for a in reg.get("assets") or []:
                fname = a.get("file")
                ra = rel_assets.get(fname)
                if ra is None:
                    reasons.append(f"asset {fname!r} missing from Release")
                    continue
                if ra.get("id") != a.get("asset_id"):
                    reasons.append(
                        f"asset {fname!r} asset_id {a.get('asset_id')!r} != {ra.get('id')!r}"
                    )
                if ra.get("size") != a.get("size"):
                    reasons.append(
                        f"asset {fname!r} size {a.get('size')!r} != {ra.get('size')!r}"
                    )
                if ra.get("browser_download_url") != a.get("download_url"):
                    reasons.append(
                        f"asset {fname!r} download_url changed"
                    )
        if reasons:
            notes.append(
                f"REPACK-ALERT {plugin_id} {version}: "
                + "; ".join(reasons)
                + "; refusing to overwrite"
            )
        else:
            print(f"OK {plugin_id} {version}: already registered, unchanged")
        return
    # New version: verify everything from the Release itself.
    assets_by_name = {a.get("name"): a for a in rel.get("assets") or []}
    if "release-assets.json" not in assets_by_name:
        print(f"SKIP {plugin_id} {version}: release has no release-assets.json")
        return
    assets_doc_raw = json.loads(
        gh.download(assets_by_name["release-assets.json"]["browser_download_url"])
        .decode("utf-8"))
    declared = parse_assets_doc(assets_doc_raw)
    assets = []
    manifests: list[tuple[str, dict]] = []
    asset_modes: list[tuple[str, str | None]] = []
    check_local_meta = dry_run or not write
    for decl in declared:
        asset = assets_by_name.get(decl["file"])
        if asset is None:
            raise RuntimeError(
                f"{plugin_id} {version}: release-assets.json lists "
                f"{decl['file']!r} but the Release has no such asset")
        zip_bytes = gh.download(asset["browser_download_url"])
        manifest = validate_package_zip(
            zip_bytes, plugin_id=plugin_id, version=version,
            reg_type=reg_type if check_local_meta else None,
            reg_name=reg_name if check_local_meta else None)
        manifests.append((decl["file"], manifest))
        cur_mode = manifest.get("mode")
        asset_modes.append((decl["file"], cur_mode))
        if decl["os"] == "any" and decl["arch"] not in ("any", None):
            raise RuntimeError(
                f"{plugin_id} {version}: os=any with concrete arch is rejected")
        if cur_mode == "managed" and decl["os"] in ("any", None):
            raise RuntimeError(
                f"{plugin_id} {version}: managed artifacts need a concrete os")
        assets.append({
            "file": decl["file"],
            "asset_id": asset["id"],
            "download_url": asset["browser_download_url"],
            "sha256": hashlib.sha256(zip_bytes).hexdigest(),
            "size": len(zip_bytes),
            "os": decl["os"], "arch": decl["arch"],
            "min_service_version": decl.get("min_service_version"),
            "max_service_version": decl.get("max_service_version"),
        })
    if len({mval for _, mval in asset_modes}) > 1:
        details = ", ".join(f"{fname}={mval!r}" for fname, mval in asset_modes)
        raise RuntimeError(
            f"{plugin_id} {version}: inconsistent manifest mode across assets ({details})"
        )
    mode = asset_modes[0][1] if asset_modes else None
    entry = {
        "version": version, "tag": tag, "mode": mode,
        "commit_sha": gh.commit_sha_for_tag(repo, tag),
        "release_id": rel["id"],
        "prerelease": bool(rel.get("prerelease")),
        "assets": assets,
    }
    if entry["prerelease"] != prerelease_suffix:
        raise RuntimeError(
            f"{plugin_id} {version}: prerelease suffix does not match "
            f"the Release pre-release flag")
    summary = (f"NEW {plugin_id} {version} ({tag}, mode={mode}, "
               f"release_id={rel['id']}, "
               + ", ".join(f"{a['file']} sha256={a['sha256'][:12]}… "
                           f"size={a['size']}" for a in assets) + ")")
    if dry_run or not write:
        print(summary)
        notes.append(summary)
        return
    repo_root = reg_path.resolve().parents[2]
    # Fetch latest origin/main after downloading assets so registration
    # name/type checks, candidate base, and revisions all use current main.
    run(["git", "fetch", "origin", "main"], cwd=repo_root)
    origin_rel, origin_main_doc = _find_plugin_in_git_ref(
        repo_root, "origin/main", plugin_id
    )
    if origin_rel is None or origin_main_doc is None:
        print(f"SKIP {plugin_id} {version}: plugin not found on origin/main")
        return
    if origin_main_doc.get("repo") != repo:
        print(
            f"SKIP {plugin_id} {version}: origin/main repo "
            f"{origin_main_doc.get('repo')!r} != {repo!r}"
        )
        return
    origin_main_v = next(
        (
            v for v in (origin_main_doc.get("versions") or [])
            if isinstance(v, dict) and str(v.get("version")) == version
        ),
        None,
    )
    if origin_main_v is not None:
        mismatches = _candidate_version_mismatches(origin_main_v, entry)
        if mismatches:
            notes.append(
                f"REPACK-ALERT {plugin_id} {version}: origin/main "
                f"differs from current Release ({'; '.join(mismatches)}); "
                f"refusing to overwrite"
            )
        else:
            print(f"OK {plugin_id} {version}: already registered on origin/main, skipping")
        return
    origin_manifest_problems = _check_manifests_against_registration(
        manifests, origin_main_doc, "origin/main"
    )
    if origin_manifest_problems:
        raise RuntimeError(
            f"{plugin_id} {version}: package manifest does not match origin/main "
            f"registration ({'; '.join(origin_manifest_problems)})"
        )
    print(summary)
    notes.append(summary)
    branch = f"{branch_prefix}/{plugin_id}-{version}"
    main_revs = _read_git_revisions(repo_root, "origin/main")
    main_cat_rev = main_revs[0] if main_revs is not None else None
    remote_head = run(
        ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"],
        cwd=repo_root,
    )
    has_remote_branch = bool(remote_head.stdout.strip())
    if has_remote_branch:
        run(["git", "fetch", "origin",
             f"refs/heads/{branch}:refs/remotes/origin/{branch}"],
            cwd=repo_root)
        start_ref = f"origin/{branch}"
    else:
        start_ref = "origin/main"
    with tempfile.TemporaryDirectory() as wt_tmp:
        wt_path = Path(wt_tmp) / "wt"
        run(["git", "worktree", "add", "--detach", str(wt_path), start_ref],
            cwd=repo_root)
        try:
            wt_rel, branch_doc = _find_plugin_in_worktree(wt_path, plugin_id)
            if wt_rel is None or branch_doc is None:
                print(f"SKIP {plugin_id} {version}: plugin not found on {start_ref}")
                return
            if branch_doc.get("repo") != repo:
                print(
                    f"SKIP {plugin_id} {version}: {start_ref} repo "
                    f"{branch_doc.get('repo')!r} != {repo!r}"
                )
                return
            branch_manifest_problems = _check_manifests_against_registration(
                manifests, branch_doc, start_ref
            )
            if branch_manifest_problems:
                raise RuntimeError(
                    f"{plugin_id} {version}: package manifest does not match {start_ref} "
                    f"registration ({'; '.join(branch_manifest_problems)})"
                )
            wt_reg_path = wt_path / wt_rel
            text = wt_reg_path.read_text(encoding="utf-8")
            existing_branch_v = next(
                (
                    v for v in (branch_doc.get("versions") or [])
                    if isinstance(v, dict) and str(v.get("version")) == version
                ),
                None,
            )
            if has_remote_branch and existing_branch_v is not None:
                mismatches = _candidate_version_mismatches(existing_branch_v, entry)
                if mismatches:
                    notes.append(
                        f"REPACK-ALERT {plugin_id} {version}: candidate branch {branch} "
                        f"differs from current Release ({'; '.join(mismatches)}); "
                        f"refusing to reuse commit or open PR"
                    )
                    return
                wt_rev_path = wt_path / "registry" / "revision.yaml"
                branch_revs = (
                    _read_revisions_from_text(
                        wt_rev_path.read_text(encoding="utf-8"), str(wt_rev_path)
                    )
                    if wt_rev_path.exists()
                    else None
                )
                mb_proc = run(
                    ["git", "merge-base", "origin/main", f"origin/{branch}"],
                    cwd=repo_root,
                )
                merge_base = mb_proc.stdout.strip()
                mb_revs = _read_git_revisions(repo_root, merge_base)
                branch_bumped_rev = (
                    branch_revs is not None
                    and mb_revs is not None
                    and branch_revs[1] > mb_revs[1]
                )
                if _candidate_needs_refresh(
                    repo_root, branch, main_revs, branch_bumped_rev=branch_bumped_rev
                ):
                    origin_rel_posix = origin_rel.as_posix()
                    merge_proc = run(
                        ["git", "merge", "--no-commit", "--no-ff", "origin/main"],
                        cwd=wt_path,
                        check=False,
                    )
                    if merge_proc.returncode != 0:
                        unmerged_proc = run(
                            ["git", "diff", "--name-only", "--diff-filter=U", "-z"],
                            cwd=wt_path,
                        )
                        unmerged = [p for p in unmerged_proc.stdout.split("\0") if p]
                        allowed = {"registry/revision.yaml", origin_rel_posix}
                        if not unmerged or not set(unmerged).issubset(allowed):
                            run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                            raise RuntimeError(
                                f"{plugin_id} {version}: candidate branch {branch} "
                                f"cannot merge origin/main cleanly "
                                f"({unmerged or merge_proc.stderr.strip()})"
                            )
                        if origin_rel_posix in unmerged:
                            _, mb_doc = _find_plugin_in_git_ref(
                                repo_root, merge_base, plugin_id
                            )
                            if bool(existing_branch_v.get("approved")) or not _candidate_only_added_version(
                                mb_doc, branch_doc, version
                            ):
                                run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                                raise RuntimeError(
                                    f"{plugin_id} {version}: candidate branch {branch} has "
                                    f"non-append registration conflict in {origin_rel_posix}; "
                                    f"manual resolution required"
                                )
                            run(
                                ["git", "checkout", "--theirs", "--", origin_rel_posix],
                                cwd=wt_path,
                            )
                            theirs_path = wt_path / origin_rel
                            theirs_text = theirs_path.read_text(encoding="utf-8")
                            theirs_path.write_text(
                                insert_version_block(theirs_text, render_version_block(entry)),
                                encoding="utf-8",
                            )
                            run(["git", "add", origin_rel_posix], cwd=wt_path)
                        if "registry/revision.yaml" in unmerged:
                            run(
                                ["git", "checkout", "--theirs", "--", "registry/revision.yaml"],
                                cwd=wt_path,
                            )
                            run(["git", "add", "registry/revision.yaml"], cwd=wt_path)
                    merged_rel, merged_doc = _find_plugin_in_worktree(wt_path, plugin_id)
                    if merged_rel is None or merged_doc is None:
                        run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                        raise RuntimeError(
                            f"{plugin_id} {version}: plugin missing after merging "
                            f"origin/main into {branch}"
                        )
                    merged_manifest_problems = _check_manifests_against_registration(
                        manifests, merged_doc, "merged registration"
                    )
                    if merged_manifest_problems:
                        run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                        raise RuntimeError(
                            f"{plugin_id} {version}: package manifest does not match "
                            f"merged registration ({'; '.join(merged_manifest_problems)})"
                        )
                    merged_v = next(
                        (
                            v for v in (merged_doc.get("versions") or [])
                            if isinstance(v, dict) and str(v.get("version")) == version
                        ),
                        None,
                    )
                    if merged_v is None or _candidate_version_mismatches(merged_v, entry):
                        run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                        raise RuntimeError(
                            f"{plugin_id} {version}: verified version entry changed or "
                            f"lost after merging origin/main into {branch}"
                        )
                    if not check_registration_file(str(wt_path / merged_rel)):
                        run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                        raise RuntimeError(
                            f"{plugin_id} {version}: merged registration failed "
                            f"check_registration"
                        )
                    if main_revs is not None and wt_rev_path.exists():
                        cur_cat_rev, cur_rev_rev = _read_revisions_from_text(
                            wt_rev_path.read_text(encoding="utf-8"), str(wt_rev_path)
                        )
                        main_cat_rev_v, main_rev_rev_v = main_revs
                        branch_cat_rev_v = branch_revs[0] if branch_revs is not None else 0
                        branch_rev_rev_v = branch_revs[1] if branch_revs is not None else 0
                        target_cat_rev = max(main_cat_rev_v + 1, branch_cat_rev_v)
                        target_rev_rev = (
                            max(main_rev_rev_v + 1, branch_rev_rev_v)
                            if branch_bumped_rev
                            else max(main_rev_rev_v, branch_rev_rev_v)
                        )
                        rev_changed = False
                        if cur_cat_rev < target_cat_rev:
                            _set_revision_field(wt_rev_path, "catalog_revision", target_cat_rev)
                            rev_changed = True
                        if cur_rev_rev < target_rev_rev:
                            _set_revision_field(wt_rev_path, "revocations_revision", target_rev_rev)
                            rev_changed = True
                        if rev_changed:
                            run(["git", "add", "registry/revision.yaml"], cwd=wt_path)
                    rev_ok, rev_msg = _check_worktree_revision(wt_path, "origin/main")
                    if not rev_ok:
                        run(["git", "merge", "--abort"], cwd=wt_path, check=False)
                        raise RuntimeError(
                            f"{plugin_id} {version}: refreshed candidate failed "
                            f"check_revision ({rev_msg}); manual resolution required"
                        )
                    run(
                        ["git", "commit", "-m",
                         f"Update {plugin_id} {version} candidate against main"],
                        cwd=wt_path,
                    )
                    run(
                        ["git", "push", "origin", f"HEAD:refs/heads/{branch}"],
                        cwd=wt_path,
                    )
                    print(
                        f"OK {plugin_id} {version}: refreshed candidate branch "
                        f"{branch} against origin/main"
                    )
                else:
                    print(f"OK {plugin_id} {version}: already committed on branch {branch}, checking PR")
            else:
                wt_reg_path.write_text(
                    insert_version_block(text, render_version_block(entry)),
                    encoding="utf-8")
                if not check_registration_file(str(wt_reg_path)):
                    raise RuntimeError(
                        f"{plugin_id} {version}: generated registration failed check_registration"
                    )
                add_paths = [str(wt_rel)]
                wt_rev_path = wt_path / "registry" / "revision.yaml"
                min_rev = (main_cat_rev + 1) if main_cat_rev is not None else None
                if bump_catalog_revision(wt_rev_path, min_value=min_rev):
                    add_paths.append(str(Path("registry") / "revision.yaml"))
                run(["git", "add", *add_paths], cwd=wt_path)
                run(["git", "commit", "-m",
                     f"Submit {plugin_id} {version} as a version candidate"],
                    cwd=wt_path)
                run(["git", "push", "origin", f"HEAD:refs/heads/{branch}"],
                    cwd=wt_path)
            pr_list = run(["gh", "pr", "list", "--base", "main",
                           "--state", "open", "--head", branch,
                           "--json", "number,url", "--jq", ".[0]"],
                          cwd=repo_root)
            if pr_list.stdout.strip() and pr_list.stdout.strip() != "null":
                print(f"PR already exists for {branch}: {pr_list.stdout.strip()}")
            else:
                body = (
                    f"## Version candidate: {plugin_id} {version}\n\n"
                    f"- Release: {rel['html_url']} "
                    f"({'pre-release' if entry['prerelease'] else 'formal release'})\n"
                    f"- Tag: {tag}, commit {entry['commit_sha']}, "
                    f"Release ID {rel['id']}\n"
                    f"- Mode: {mode}\n"
                    + "".join(
                        f"- Asset: {a['file']}, asset ID {a['asset_id']}, "
                        f"size {a['size']} bytes, SHA-256 {a['sha256']}\n"
                        for a in assets)
                    + "\nDiscovered and verified by scripts/discover.py: "
                      "release-assets.json and every ZIP were re-downloaded "
                      "from this Release and the package manifest was checked "
                      "against the registration.\n"
                )
                created = run(["gh", "pr", "create", "--base", "main",
                               "--head", branch,
                               "--title",
                               f"Submit {plugin_id} {version} as a version candidate",
                               "--body", body], cwd=repo_root)
                print(f"PR created: {created.stdout.strip()}")
        finally:
            run(["git", "worktree", "remove", "--force", str(wt_path)],
                cwd=repo_root, check=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="report only; never write, open a PR or an issue")
    parser.add_argument("--write", action="store_true",
                        help="update registration files and open candidate PRs")
    parser.add_argument("--token-env", default="GH_TOKEN",
                        help="environment variable holding the API token")
    parser.add_argument("--repo-root", default=".",
                        help="repository root containing registry/plugins")
    parser.add_argument("--branch-prefix", default="discover",
                        help="branch prefix for candidate PRs")
    parser.add_argument("--alert-issues", action="store_true",
                        help="open an issue for repack alerts (default: only report)")
    args = parser.parse_args(argv)
    if args.write and args.dry_run:
        parser.error("--write and --dry-run are mutually exclusive")
    token = os.environ.get(args.token_env) or None
    gh = GitHub(token)
    root = Path(args.repo_root)
    reg_dir = root / REGISTRY_DIRNAME
    files = sorted(p for p in reg_dir.glob("*.yaml")
                   if not p.name.startswith("_"))
    notes: list[str] = []
    repack_alerts: list[str] = []
    errors: list[str] = []
    for path in files:
        try:
            found = discover_plugin(gh, path, dry_run=args.dry_run,
                                    write=args.write,
                                    branch_prefix=args.branch_prefix)
        except Exception as e:  # keep scanning the other plugins
            err_msg = f"ERROR {path.name}: {e}"
            print(err_msg, file=sys.stderr)
            errors.append(err_msg)
            notes.append(err_msg)
            continue
        for n in found:
            if n.startswith("REPACK-ALERT"):
                repack_alerts.append(n)
            elif n.startswith("ERROR "):
                errors.append(n)
            notes.append(n)
    if repack_alerts:
        print("\n".join(repack_alerts), file=sys.stderr)
        if args.alert_issues and args.write:
            for alert in repack_alerts:
                run(["gh", "issue", "create", "--title",
                     f"[discover] possible repack: {alert.split()[1]}",
                     "--body", alert], cwd=root, check=False)
    print(f"discover done: {len(notes)} note(s), "
          f"{len(repack_alerts)} repack alert(s), {len(errors)} error(s)")
    return 1 if (repack_alerts or errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
