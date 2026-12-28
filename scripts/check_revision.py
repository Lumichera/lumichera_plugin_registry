#!/usr/bin/env python3
"""校验候选 PR 是否按规则递增 catalog_revision / revocations_revision。

用法：
  python3 scripts/check_revision.py --base-ref <git 引用>
      [--registry-dir registry/plugins] [--revision-file registry/revision.yaml]

规则：
- registry/revision.yaml 中的 catalog_revision 与 revocations_revision 必须是正整数；
- 相对 --base-ref，修订号不得回退；
- 任一插件的目录视图（plugin_id / repo / schema_version / type / name /
  description / author / homepage / 去掉 approved 的 versions）发生变化时，
  catalog_revision 必须严格递增；
- 仅将 approved 从 false 改为 true（approved-flip PR）不改变目录视图，
  不要求递增 catalog_revision；
- 任一插件的撤销视图（revocations / revocation_releases）发生变化时，
  revocations_revision 必须严格递增；
- 基线中的撤销规则不得修改（含所属 plugin_id）或直接删除：移出
  revocations 的 ID 必须列入 revocation_releases；
- 基线中的 revocation_releases 条目必须保留。
"""
import argparse
import glob
import os
import subprocess
import sys

try:
    import yaml
except ImportError:
    print("PyYAML 未安装：pip install pyyaml", file=sys.stderr)
    sys.exit(2)

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import registry_rules


def _git_run(args):
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8"
    )


def _is_pos_int(val):
    return isinstance(val, int) and not isinstance(val, bool) and val >= 1


def _parse_revision_data(data, label):
    if not isinstance(data, dict):
        raise ValueError(f"{label} 顶层必须是映射")
    cat = data.get("catalog_revision")
    rev = data.get("revocations_revision")
    if not _is_pos_int(cat):
        raise ValueError(f"{label}: catalog_revision 必须是正整数（实际 {cat!r}）")
    if not _is_pos_int(rev):
        raise ValueError(f"{label}: revocations_revision 必须是正整数（实际 {rev!r}）")
    return cat, rev


def _norm_bound(val):
    return None if val in (None, "") else str(val)


def _normalize_catalog_entry(data):
    versions = []
    for v in data.get("versions") or []:
        if not isinstance(v, dict):
            continue
        item = {k: val for k, val in v.items() if k != "approved"}
        assets = []
        for a in v.get("assets") or []:
            if not isinstance(a, dict):
                continue
            na = dict(a)
            na["min_service_version"] = _norm_bound(na.get("min_service_version"))
            na["max_service_version"] = _norm_bound(na.get("max_service_version"))
            assets.append(na)
        item["assets"] = assets
        versions.append(item)
    return {
        "plugin_id": data.get("plugin_id"),
        "repo": data.get("repo"),
        "schema_version": data.get("schema_version"),
        "type": data.get("type"),
        "name": data.get("name"),
        **registry_rules.catalog_metadata(data),
        "versions": versions,
    }


def _append_revocations(data, rules, releases, seen_releases):
    pid = data.get("plugin_id")
    for rule in data.get("revocations") or []:
        if isinstance(rule, dict):
            rules.append({"plugin_id": pid, **rule})
    for rid in data.get("revocation_releases") or []:
        if rid not in seen_releases:
            seen_releases.add(rid)
            releases.append(rid)


def _repo_rel_posix(path, repo_root):
    return os.path.relpath(os.path.abspath(path), repo_root).replace("\\", "/")


def _read_git_file_if_exists(base_ref, git_path):
    ls_proc = _git_run(["ls-tree", "-z", "--name-only", base_ref, "--", git_path])
    if ls_proc.returncode != 0:
        raise RuntimeError(f"检查基线文件 {git_path} 失败：{ls_proc.stderr.strip()}")
    if not ls_proc.stdout.strip("\0"):
        return None
    show_proc = _git_run(["show", f"{base_ref}:{git_path}"])
    if show_proc.returncode != 0:
        raise RuntimeError(f"读取基线 {base_ref}:{git_path} 失败：{show_proc.stderr.strip()}")
    return show_proc.stdout


def _load_current_plugins(registry_dir):
    cat_view = {}
    rules = []
    releases = []
    seen_releases = set()
    for path in sorted(glob.glob(os.path.join(registry_dir, "*.yaml"))):
        base = os.path.basename(path)
        if base.startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        cat_view[base] = _normalize_catalog_entry(data)
        _append_revocations(data, rules, releases, seen_releases)
    return cat_view, (rules, releases)


def _load_base_plugins(base_ref, registry_git_dir):
    prefix = registry_git_dir.rstrip("/") + "/"
    ls_proc = _git_run(["ls-tree", "-z", "--name-only", base_ref, "--", prefix])
    if ls_proc.returncode != 0:
        raise RuntimeError(f"列出基线目录 {prefix} 失败：{ls_proc.stderr.strip()}")
    cat_view = {}
    rules = []
    releases = []
    seen_releases = set()
    for git_path in sorted(p for p in ls_proc.stdout.split("\0") if p):
        if not git_path.endswith(".yaml"):
            continue
        base = os.path.basename(git_path)
        if base.startswith("_"):
            continue
        show_proc = _git_run(["show", f"{base_ref}:{git_path}"])
        if show_proc.returncode != 0:
            raise RuntimeError(f"读取基线 {base_ref}:{git_path} 失败：{show_proc.stderr.strip()}")
        data = yaml.safe_load(show_proc.stdout) or {}
        cat_view[base] = _normalize_catalog_entry(data)
        _append_revocations(data, rules, releases, seen_releases)
    return cat_view, (rules, releases)


def main(argv):
    parser = argparse.ArgumentParser(description="检查目录/撤销修订号是否随变更递增")
    parser.add_argument("--base-ref", required=True, help="基线 Git 引用（如 origin/main）")
    parser.add_argument("--registry-dir", default="registry/plugins", help="插件登记目录")
    parser.add_argument("--revision-file", default="registry/revision.yaml", help="修订号配置文件")
    args = parser.parse_args(argv[1:])

    if not os.path.exists(args.revision_file):
        print(f"FAIL: 缺少 {args.revision_file}", file=sys.stderr)
        return 1
    try:
        with open(args.revision_file, encoding="utf-8") as f:
            cur_rev_raw = yaml.safe_load(f) or {}
        cur_cat_rev, cur_rev_rev = _parse_revision_data(cur_rev_raw, args.revision_file)
    except Exception as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1

    probe = _git_run(["rev-parse", "--verify", "--quiet", f"{args.base_ref}^{{commit}}"])
    if probe.returncode != 0:
        print(f"FAIL: 无法解析基线 Git 引用 {args.base_ref!r}：{probe.stderr.strip() or '引用不存在'}",
              file=sys.stderr)
        return 1

    root_proc = _git_run(["rev-parse", "--show-toplevel"])
    if root_proc.returncode != 0:
        print(f"FAIL: 无法获取 Git 仓库根目录：{root_proc.stderr.strip()}", file=sys.stderr)
        return 1
    repo_root = root_proc.stdout.strip()

    try:
        rev_git_path = _repo_rel_posix(args.revision_file, repo_root)
        base_rev_text = _read_git_file_if_exists(args.base_ref, rev_git_path)
        reg_git_dir = _repo_rel_posix(args.registry_dir, repo_root)
        base_cat_view, base_rev_view = _load_base_plugins(args.base_ref, reg_git_dir)
        cur_cat_view, cur_rev_view = _load_current_plugins(args.registry_dir)
    except Exception as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1

    if base_rev_text is None:
        print(f"revision 校验通过（基线 {args.base_ref} 尚无 {rev_git_path}）："
              f"catalog_revision={cur_cat_rev}, revocations_revision={cur_rev_rev}")
        return 0

    try:
        base_rev_raw = yaml.safe_load(base_rev_text) or {}
        base_cat_rev, base_rev_rev = _parse_revision_data(
            base_rev_raw, f"{args.base_ref}:{rev_git_path}"
        )
    except Exception as e:
        print(f"FAIL: 基线修订文件解析失败：{e}", file=sys.stderr)
        return 1

    # 宿主缓存已见过的规则与解除记录：同 ID 内容变化或复用已解除的 ID，
    # 都会使其拒绝整份撤销清单。
    failures = []
    base_rules, base_releases = base_rev_view
    cur_rules, cur_releases = cur_rev_view
    cur_by_id = {str(r.get("id")): r for r in cur_rules}
    released = {str(r) for r in cur_releases}
    for rule in base_rules:
        rid = str(rule.get("id"))
        if rid in cur_by_id:
            if cur_by_id[rid] != rule:
                failures.append(
                    f"撤销规则 {rid!r} 的内容（含所属 plugin_id）相对 {args.base_ref} "
                    "已变更；需要修改时请新增一条新 ID 的规则并解除旧 ID"
                )
        elif rid not in released:
            failures.append(
                f"撤销规则 {rid!r} 相对 {args.base_ref} 已被删除；解除撤销必须将其 ID "
                "列入 revocation_releases"
            )
    for rid in sorted({str(r) for r in base_releases} - released):
        failures.append(
            f"解除记录 {rid!r} 相对 {args.base_ref} 已被删除；"
            "revocation_releases 中的历史 ID 必须保留且不得复用"
        )
    if cur_cat_rev < base_cat_rev:
        failures.append(
            f"catalog_revision 不允许回退（{base_cat_rev} -> {cur_cat_rev}）"
        )
    if cur_rev_rev < base_rev_rev:
        failures.append(
            f"revocations_revision 不允许回退（{base_rev_rev} -> {cur_rev_rev}）"
        )
    if cur_cat_view != base_cat_view and cur_cat_rev <= base_cat_rev:
        failures.append(
            f"目录登记内容相对 {args.base_ref} 已变更，必须在 {args.revision_file} "
            f"中递增 catalog_revision（当前 {cur_cat_rev}，基线 {base_cat_rev}）"
        )
    if cur_rev_view != base_rev_view and cur_rev_rev <= base_rev_rev:
        failures.append(
            f"撤销规则或解除列表相对 {args.base_ref} 已变更，必须在 {args.revision_file} "
            f"中递增 revocations_revision（当前 {cur_rev_rev}，基线 {base_rev_rev}）"
        )

    if failures:
        for msg in failures:
            print(f"FAIL: {msg}", file=sys.stderr)
        return 1

    print(
        f"revision 校验通过：catalog_revision {base_cat_rev} -> {cur_cat_rev}, "
        f"revocations_revision {base_rev_rev} -> {cur_rev_rev}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
