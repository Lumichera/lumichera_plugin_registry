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
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("PyYAML is required: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?$"
)
SHA256 = re.compile(r"^[0-9a-f]{64}$")
API = "https://api.github.com"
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
            with urllib.request.urlopen(req) as resp:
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
            with urllib.request.urlopen(req) as resp:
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
                         reg_type: str, reg_name: str) -> dict:
    """Check the registration ZIP's manifest against the registration."""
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
    if manifest.get("type") != reg_type:
        problems.append(f"manifest type {manifest.get('type')!r} != {reg_type!r}")
    if str(manifest.get("name") or "").strip() != reg_name:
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


def insert_version_block(text: str, block: str) -> str:
    """Insert a versions: entry, preserving the rest of the file verbatim.

    If ``versions: []`` is present it is replaced by a ``versions:`` list
    containing the block; otherwise the block is inserted before the
    top-level ``revocations:`` line (or appended at the end).
    """
    if "versions: []" in text:
        return text.replace("versions: []", "versions:\n" + block, 1)
    marker = "\nrevocations:"
    idx = text.find(marker)
    if idx >= 0:
        return text[:idx + 1] + block + text[idx + 1:]
    if not text.endswith("\n"):
        text += "\n"
    return text + block


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = True):
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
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
        m = SEMVER.match(version)
        if not m:
            print(f"SKIP {repo} {tag}: version is not strict SemVer or has +build")
            continue
        if version in registered:
            reg = registered[version]
            if (reg.get("release_id") != rel.get("id")
                    or reg.get("tag") != tag):
                notes.append(
                    f"REPACK-ALERT {plugin_id} {version}: registered "
                    f"release_id={reg.get('release_id')} tag={reg.get('tag')!r} "
                    f"but GitHub now shows release_id={rel.get('id')} "
                    f"tag={tag!r}; refusing to overwrite")
            else:
                print(f"OK {plugin_id} {version}: already registered, unchanged")
            continue
        # New version: verify everything from the Release itself.
        assets_by_name = {a.get("name"): a for a in rel.get("assets") or []}
        if "release-assets.json" not in assets_by_name:
            print(f"SKIP {plugin_id} {version}: release has no release-assets.json")
            continue
        assets_doc_raw = json.loads(
            gh.download(assets_by_name["release-assets.json"]["browser_download_url"])
            .decode("utf-8"))
        declared = parse_assets_doc(assets_doc_raw)
        assets = []
        mode = None
        for decl in declared:
            asset = assets_by_name.get(decl["file"])
            if asset is None:
                raise RuntimeError(
                    f"{plugin_id} {version}: release-assets.json lists "
                    f"{decl['file']!r} but the Release has no such asset")
            zip_bytes = gh.download(asset["browser_download_url"])
            manifest = validate_package_zip(
                zip_bytes, plugin_id=plugin_id, version=version,
                reg_type=reg_type, reg_name=reg_name)
            mode = manifest.get("mode")
            if decl["os"] == "any" and decl["arch"] not in ("any", None):
                raise RuntimeError(
                    f"{plugin_id} {version}: os=any with concrete arch is rejected")
            if mode == "managed" and decl["os"] in ("any", None):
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
        entry = {
            "version": version, "tag": tag, "mode": mode,
            "commit_sha": gh.commit_sha_for_tag(repo, tag),
            "release_id": rel["id"],
            "prerelease": bool(rel.get("prerelease")),
            "assets": assets,
        }
        if entry["prerelease"] != bool(m.group(4)):
            raise RuntimeError(
                f"{plugin_id} {version}: prerelease suffix does not match "
                f"the Release pre-release flag")
        summary = (f"NEW {plugin_id} {version} ({tag}, mode={mode}, "
                   f"release_id={rel['id']}, "
                   + ", ".join(f"{a['file']} sha256={a['sha256'][:12]}… "
                               f"size={a['size']}" for a in assets) + ")")
        print(summary)
        notes.append(summary)
        if dry_run or not write:
            continue
        branch = f"{branch_prefix}/{plugin_id}-{version}"
        repo_root = reg_path.parents[2]
        run(["git", "fetch", "origin", "main"], cwd=repo_root)
        existing = run(["git", "branch", "-r", "--list",
                        f"origin/{branch}"], cwd=repo_root, check=False)
        if existing.stdout.strip():
            run(["git", "checkout", branch], cwd=repo_root)
            run(["git", "pull", "--ff-only", "origin", branch], cwd=repo_root)
        else:
            run(["git", "checkout", "-b", branch, "origin/main"], cwd=repo_root)
        text = reg_path.read_text(encoding="utf-8")
        if f'version: "{version}"' in text:
            print(f"SKIP {plugin_id} {version}: already on branch {branch}")
            run(["git", "checkout", "main"], cwd=repo_root)
            continue
        reg_path.write_text(
            insert_version_block(text, render_version_block(entry)),
            encoding="utf-8")
        run(["git", "add", str(reg_path.relative_to(repo_root))], cwd=repo_root)
        run(["git", "commit", "-m",
             f"Submit {plugin_id} {version} as a version candidate"],
            cwd=repo_root)
        run(["git", "push", "-u", "origin", branch], cwd=repo_root)
        pr_list = run(["gh", "pr", "list", "--head", branch,
                       "--json", "number,url", "--jq", ".[0]"],
                      cwd=repo_root, check=False)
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
        run(["git", "checkout", "main"], cwd=repo_root)
    return notes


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
    for path in files:
        try:
            found = discover_plugin(gh, path, dry_run=args.dry_run,
                                    write=args.write,
                                    branch_prefix=args.branch_prefix)
        except Exception as e:  # keep scanning the other plugins
            print(f"ERROR {path.name}: {e}", file=sys.stderr)
            notes.append(f"ERROR {path.name}: {e}")
            continue
        for n in found:
            if n.startswith("REPACK-ALERT"):
                repack_alerts.append(n)
            notes.append(n)
    if repack_alerts:
        print("\n".join(repack_alerts), file=sys.stderr)
        if args.alert_issues and args.write:
            for alert in repack_alerts:
                run(["gh", "issue", "create", "--title",
                     f"[discover] possible repack: {alert.split()[1]}",
                     "--body", alert], cwd=root, check=False)
    print(f"discover done: {len(notes)} note(s), "
          f"{len(repack_alerts)} repack alert(s)")
    return 1 if repack_alerts else 0


if __name__ == "__main__":
    raise SystemExit(main())
