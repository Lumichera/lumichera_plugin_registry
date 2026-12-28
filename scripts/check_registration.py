#!/usr/bin/env python3
"""登记文件格式校验（候选 PR 检查用）。

用法：
  python3 scripts/check_registration.py registry/plugins/*.yaml
  python3 scripts/check_registration.py --no-repack registry/plugins/*.yaml

规则（依据最新插件开发指南 2026-12-18、总修订计划 §2.1、运维方案）：
- 必填字段齐全；schema_version == 1；type 属于公开类型白名单。
- 展示元数据 description / author 必须为非空值；此必填校验适用于所有登记，不受历史版本豁免影响，且两项内容应与包内 manifest 一致。
  homepage 可省略或留空；填写时必须是 HTTP(S) 链接。
- 新版本仅允许 Storage / MediaProcessing + managed 或
  FaceDetect/ImageTextToVector/GeoDetect + external；Backup 与未知类型拒绝（历史 example-plugin 1.0.0 的旧类型/模式仅按精确指纹豁免）。
- version 是严格 SemVer，禁止 `+build` 元数据；tag 必须恰为 `v<version>`
  （与包内 manifest.version 的一致性由验包步骤核对）。
- 预发布后缀与登记的 prerelease 标记必须相符。
- 制品字段与 release-assets.json 对齐：file 为纯文件名 .zip、download_url
  为严格 GitHub Release 形式（无查询串）、size > 0 且 <= 512 MiB、
  os/arch 为小写 token、min/max_service_version 显式声明（空值 = 无界）。
- 拒绝 os=any 搭配具体 arch；any/any 仅允许 external；Storage 版本必须
  声明版本级 storage_type / storage_protocol_version / transport；
  MediaProcessing 版本必须声明版本级 media_protocol_version / transport，
  且不得声明 Storage 专属字段。
- 同一插件同一版本同一 (os, arch) 的宿主闭区间不得交叠（含端点）。
- 同一版本只批准一组固定制品：同版本重复出现且制品不一致 -> 失败。
- 撤销规则按宿主的解析约束校验（允许字段、scope 与字段组合、
  version_range 语法、公开原因）；规则 ID 跨全部登记文件唯一，且不得同时
  出现在解除列表。
- --no-repack：与 main 分支已登记的同一版本比对，任一身份/制品/Storage
  元数据字段变化 -> 失败（拒绝覆盖；修正附件必须发新版本）。

依赖：PyYAML（CI 里先 pip install pyyaml）。
"""
import argparse
import os
import re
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
from tuf_publish import _flip_approved_yaml_ast, _skip_yaml_node
import registry_rules as rules

SEMVER = rules.STRICT_SEMVER_RE
ASSET_FIELDS = (
    "file", "asset_id", "sha256", "size", "download_url",
    "os", "arch", "min_service_version", "max_service_version",
)


def fail(msg):
    print(f"FAIL: {msg}", file=sys.stderr)
    return False


def interval_overlaps(assets):
    """同 (os, arch) 分组内闭区间 [min, max] 是否交叠（含端点）。"""
    return rules.interval_overlaps(assets)


def _check_yaml_flip_structure(text, data, path):
    """核对 YAML 结构是否满足审批回写（flip-approved）的直接修改契约。

    拒绝顶层、versions 列表、版本条目或版本条目键名使用 YAML 别名/合并键，
    同时保留对值级别名（如 approved: *flag）的支持。
    """
    events = list(yaml.parse(text))
    i = 0
    while i < len(events) and isinstance(
        events[i], (yaml.StreamStartEvent, yaml.DocumentStartEvent)
    ):
        i += 1
    if i >= len(events) or not isinstance(events[i], yaml.MappingStartEvent):
        return fail(f"{path}: 顶层必须是直接声明的 YAML 映射（不能使用别名）")

    ok = True
    i += 1
    versions_count = 0
    versions_val_idx = None
    while i < len(events) and not isinstance(events[i], yaml.MappingEndEvent):
        k_ev, _k_end, val_idx = _skip_yaml_node(events, i)
        _v_ev, _v_end, after_val = _skip_yaml_node(events, val_idx)
        if isinstance(k_ev, yaml.ScalarEvent) and k_ev.value == "versions":
            versions_count += 1
            if versions_val_idx is None:
                versions_val_idx = val_idx
        i = after_val

    if versions_count == 0 and "versions" in data:
        return fail(f"{path}: versions 必须直接声明为顶层键，不能通过 YAML 别名或合并键提供")
    if versions_count > 1:
        ok = fail(f"{path}: 顶层 versions 键重复") and ok

    if versions_val_idx is None:
        return ok

    ver_ev = events[versions_val_idx]
    if isinstance(ver_ev, yaml.AliasEvent):
        return fail(f"{path}: versions 列表不能使用 YAML 别名（必须直接声明为序列）")
    if isinstance(ver_ev, yaml.ScalarEvent) and data.get("versions") is None:
        return ok
    if not isinstance(ver_ev, yaml.SequenceStartEvent):
        return fail(f"{path}: versions 必须是 YAML 序列")

    j = versions_val_idx + 1
    idx = 0
    while j < len(events) and not isinstance(events[j], yaml.SequenceEndEvent):
        item_start, _item_end, next_item = _skip_yaml_node(events, j)
        if isinstance(item_start, yaml.AliasEvent):
            ok = fail(
                f"{path}: versions[{idx}] 不能使用 YAML 别名（每个版本条目必须直接声明为映射）"
            ) and ok
        elif not isinstance(item_start, yaml.MappingStartEvent):
            ok = fail(f"{path}: versions[{idx}] 必须是 YAML 映射") and ok
        else:
            k = j + 1
            approved_count = 0
            while k < next_item - 1:
                k_ev, _k_end, val_idx = _skip_yaml_node(events, k)
                v_ev, _v_end, after_val = _skip_yaml_node(events, val_idx)
                if isinstance(k_ev, yaml.AliasEvent):
                    ok = fail(f"{path}: versions[{idx}] 的键不能使用 YAML 别名") and ok
                elif isinstance(k_ev, yaml.ScalarEvent) and k_ev.value == "approved":
                    approved_count += 1
                    if not isinstance(v_ev, (yaml.ScalarEvent, yaml.AliasEvent)):
                        ok = fail(
                            f"{path}: versions[{idx}] 的 approved 必须是标量或别名"
                        ) and ok
                k = after_val
            if approved_count > 1:
                ok = fail(f"{path}: versions[{idx}] 的 approved 键重复") and ok
        j = next_item
        idx += 1
    return ok


def check_file(path):
    ok = True
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        data = yaml.safe_load(text)
    except Exception as e:
        return fail(f"{path}: 解析失败：{e}")
    if not isinstance(data, dict):
        return fail(f"{path}: 顶层不是映射")
    ok = _check_yaml_flip_structure(text, data, path) and ok
    for field in ("plugin_id", "repo", "schema_version", "versions", "type", "name"):
        if field not in data:
            ok = fail(f"{path}: 缺少字段 {field}") and ok
    if not rules.is_strict_int(data.get("schema_version")) or data.get("schema_version") != 1:
        ok = fail(f"{path}: schema_version 必须是 1") and ok
    plugin_id = data.get("plugin_id")
    if not isinstance(plugin_id, str) or not plugin_id.strip() or plugin_id != plugin_id.strip():
        ok = fail(f"{path}: plugin_id 必须是不含首尾空白的非空字符串") and ok
    repo = data.get("repo")
    if not isinstance(repo, str) or not repo.strip() or repo != repo.strip():
        ok = fail(f"{path}: repo 必须是不含首尾空白的非空字符串") and ok
    reg_type = data.get("type")
    if not isinstance(reg_type, str) or not reg_type.strip() or reg_type != reg_type.strip():
        ok = fail(f"{path}: type 必须是不含首尾空白的非空字符串（服务端支持的公开扩展类型）") and ok
    elif reg_type == "Backup":
        ok = fail(f"{path}: type='Backup' 已收回内置，禁止新登记") and ok
    elif reg_type not in rules.TYPE_MODE:
        ok = fail(
            f"{path}: type {reg_type!r} 不受支持（允许：{', '.join(rules.SUPPORTED_TYPES)}）"
        ) and ok
    reg_name = data.get("name")
    if not isinstance(reg_name, str) or not reg_name.strip() or reg_name != reg_name.strip():
        ok = fail(f"{path}: name 必须是不含首尾空白的非空字符串") and ok
    elif len(reg_name.encode("utf-8")) > rules.MAX_NAME_BYTES:
        ok = fail(f"{path}: name 超过 {rules.MAX_NAME_BYTES} UTF-8 字节") and ok
    for meta_field, max_bytes in (("description", 512), ("author", 128), ("homepage", 512)):
        if meta_field not in data:
            if meta_field in ("description", "author"):
                ok = fail(
                    f"{path}: 缺少展示元数据 {meta_field}"
                    "（必填，与包内 manifest 一致）"
                ) and ok
            continue
        meta_val = data.get(meta_field)
        if meta_field == "homepage" and meta_val == "":
            continue
        if not isinstance(meta_val, str) or not meta_val.strip() or meta_val != meta_val.strip():
            ok = fail(f"{path}: {meta_field} 必须是不含首尾空白的非空字符串") and ok
        elif len(meta_val.encode("utf-8")) > max_bytes:
            ok = fail(f"{path}: {meta_field} 超过 {max_bytes} UTF-8 字节") and ok
    if isinstance(data.get("homepage"), str) and data.get("homepage").strip():
        if not data["homepage"].startswith(("https://", "http://")):
            ok = fail(f"{path}: homepage 必须是 http(s) 链接") and ok
    versions = data.get("versions") or []
    if not isinstance(versions, list):
        ok = fail(f"{path}: versions 必须是列表") and ok
        versions = []
    seen = {}
    for v in versions:
        if not isinstance(v, dict):
            ok = fail(f"{path}: 版本条目必须是映射") and ok
            continue
        ver_raw = v.get("version")
        ver = ver_raw if isinstance(ver_raw, str) else str(ver_raw if ver_raw is not None else "")
        problems, _meta = rules.validate_registration_version(
            v, plugin_id=plugin_id, repo=repo, reg_type=reg_type
        )
        for problem in problems:
            ok = fail(f"{path}: {problem}") and ok
        if ver in seen:
            ok = fail(f"{path}: 版本 {ver} 重复出现（同一版本只允许一组固定制品）") and ok
        seen[ver] = True

    revocations = data.get("revocations")
    revocation_ids = set()
    if revocations is not None:
        if not isinstance(revocations, list):
            ok = fail(f"{path}: revocations 必须是列表") and ok
        else:
            if revocations and not rules.is_host_plugin_id(plugin_id):
                ok = fail(
                    f"{path}: plugin_id {plugin_id!r} 不被宿主接受，撤销规则会导致整份清单被拒绝"
                    "（仅允许 1–128 位字母、数字、'_'、'-'、'.'，且不含 '..'）"
                ) and ok
            for rule in revocations:
                if not isinstance(rule, dict):
                    ok = fail(f"{path}: revocations 条目必须是映射") and ok
                    continue
                for problem in rules.revocation_rule_problems(rule):
                    ok = fail(f"{path}: {problem}") and ok
                rid = rule.get("id")
                if isinstance(rid, str):
                    if rid in revocation_ids:
                        ok = fail(f"{path}: 撤销规则 id {rid!r} 重复") and ok
                    revocation_ids.add(rid)

    rev_releases = data.get("revocation_releases")
    if rev_releases is not None:
        if not isinstance(rev_releases, list):
            ok = fail(f"{path}: revocation_releases 必须是列表") and ok
        else:
            seen_rel = set()
            for rid in rev_releases:
                if not isinstance(rid, str) or not rid or rid != rid.strip():
                    ok = fail(f"{path}: revocation_releases 条目必须是非空且无首尾空白的字符串") and ok
                    continue
                if rid in seen_rel:
                    ok = fail(f"{path}: revocation_releases 中 {rid!r} 重复") and ok
                seen_rel.add(rid)
                if rid in revocation_ids:
                    ok = fail(f"{path}: 规则 ID {rid!r} 不能同时出现在 revocations 与 revocation_releases") and ok
    if ok:
        unapproved = [
            str(v.get("version"))
            for v in versions
            if isinstance(v, dict) and v.get("approved") is not True
        ]
        if unapproved:
            try:
                _flip_approved_yaml_ast(text, set(unapproved), path)
                if len(unapproved) > 1:
                    for single_ver in unapproved:
                        _flip_approved_yaml_ast(text, {single_ver}, path)
            except SystemExit as e:
                ok = fail(f"{path}: 审批回写兼容性预检失败：{e}") and ok
    return ok


def check_revocation_ids(paths):
    """全部登记的撤销规则汇入同一份 revocations.json：ID 须跨文件唯一，
    且不得与任一文件的解除列表冲突（单文件内的问题由 check_file 报告）。"""
    rule_paths = {}
    release_paths = []
    ok = True
    for path in paths:
        if os.path.basename(path).startswith("_"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        rule_list = data.get("revocations")
        for rule in rule_list if isinstance(rule_list, list) else []:
            rid = rule.get("id") if isinstance(rule, dict) else None
            if not isinstance(rid, str):
                continue
            first = rule_paths.setdefault(rid, path)
            if first != path:
                ok = fail(f"{path}: 撤销规则 id {rid!r} 与 {first} 重复") and ok
        releases = data.get("revocation_releases")
        for rid in releases if isinstance(releases, list) else []:
            if isinstance(rid, str):
                release_paths.append((rid, path))
    for rid, path in release_paths:
        if rid in rule_paths and rule_paths[rid] != path:
            ok = fail(
                f"{path}: 解除列表中的 {rid!r} 仍在 {rule_paths[rid]} 的 revocations 中生效"
            ) and ok
    return ok


def _norm_bound(val):
    return None if val in (None, "") else str(val)


def _git_run(args):
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8"
    )


def _resolve_base_ref(base_ref):
    if base_ref:
        probe = _git_run(["rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}"])
        if probe.returncode != 0:
            fail(f"无法解析基线 Git 引用 {base_ref!r}：{probe.stderr.strip() or '引用不存在'}")
            return None
        return base_ref
    for candidate in ("main", "origin/main"):
        probe = _git_run(["rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"])
        if probe.returncode == 0:
            return candidate
    fail("无法解析基线 Git 引用 main 或 origin/main")
    return None


def _compare_against_baseline(path, old_data, new_data):
    ok = True
    old_versions_list = old_data.get("versions") or []
    if old_versions_list:
        for bind_key in ("plugin_id", "repo"):
            if old_data.get(bind_key) != new_data.get(bind_key):
                ok = fail(
                    f"{path}: 已有版本登记时不允许修改 {bind_key} "
                    f"（{old_data.get(bind_key)!r} -> {new_data.get(bind_key)!r}）"
                ) and ok

    old_by_ver = {str(v.get("version")): v for v in old_versions_list}
    new_by_ver = {str(v.get("version")): v for v in (new_data.get("versions") or [])}

    for ver, old_v in old_by_ver.items():
        if ver not in new_by_ver:
            ok = fail(f"{path}: 已登记版本 {ver} 不允许删除") and ok
            continue
        new_v = new_by_ver[ver]
        if bool(old_v.get("approved")) and not bool(new_v.get("approved")):
            ok = fail(f"{path}: 版本 {ver} 的 approved 不允许从 true 改为 false") and ok
        for field in ("tag", "mode", "commit_sha", "release_id"):
            if old_v.get(field) != new_v.get(field):
                ok = fail(
                    f"{path}: 版本 {ver} 的 {field} 发生变化（同版本换包/篡改身份，拒绝覆盖："
                    f"{old_v.get(field)!r} -> {new_v.get(field)!r}）"
                ) and ok
        old_storage = rules.canonical_storage_meta(old_v)
        new_storage = rules.canonical_storage_meta(new_v)
        for sfield in rules.MANAGED_META_KEYS:
            if old_storage.get(sfield) != new_storage.get(sfield):
                ok = fail(
                    f"{path}: 版本 {ver} 的 {sfield} 发生变化（拒绝覆盖："
                    f"{old_storage.get(sfield)!r} -> {new_storage.get(sfield)!r}）"
                ) and ok
        if bool(old_v.get("prerelease")) != bool(new_v.get("prerelease")):
            ok = fail(f"{path}: 版本 {ver} 的 prerelease 标记发生变化（拒绝覆盖）") and ok

        old_assets = {a.get("file"): a for a in (old_v.get("assets") or [])}
        new_assets = {a.get("file"): a for a in (new_v.get("assets") or [])}
        removed = sorted(f for f in old_assets if f not in new_assets)
        added = sorted(f for f in new_assets if f not in old_assets)
        if removed:
            ok = fail(f"{path}: 版本 {ver} 删除了已登记制品 {removed}（拒绝覆盖）") and ok
        if added:
            ok = fail(f"{path}: 版本 {ver} 新增了未在同版本锁定的制品 {added}（拒绝覆盖）") and ok

        for fname in sorted(set(old_assets) & set(new_assets)):
            oa, na = old_assets[fname], new_assets[fname]
            diffs = []
            for afield in ("asset_id", "sha256", "size", "download_url", "os", "arch"):
                if oa.get(afield) != na.get(afield):
                    diffs.append(f"{afield}: {oa.get(afield)!r} -> {na.get(afield)!r}")
            for bfield in ("min_service_version", "max_service_version"):
                if _norm_bound(oa.get(bfield)) != _norm_bound(na.get(bfield)):
                    diffs.append(f"{bfield}: {oa.get(bfield)!r} -> {na.get(bfield)!r}")
            if diffs:
                ok = fail(
                    f"{path}: 版本 {ver} 制品 {fname} 发生变化（同版本换包，拒绝覆盖）："
                    + "; ".join(diffs)
                ) and ok
    return ok


def check_no_repack(paths, base_ref=None):
    """与基线分支上的登记比对（按 plugin_id 及路径匹配）：锁定插件绑定、版本身份、整组制品与历史登记存在性。"""
    resolved_ref = _resolve_base_ref(base_ref)
    if not resolved_ref:
        return False
    root_proc = _git_run(["rev-parse", "--show-toplevel"])
    if root_proc.returncode != 0:
        return fail(f"无法获取 Git 仓库根目录：{root_proc.stderr.strip()}")
    repo_root = root_proc.stdout.strip()

    git_dirs = sorted({
        os.path.relpath(os.path.dirname(os.path.abspath(p)), repo_root).replace("\\", "/")
        for p in paths
    })
    base_by_path = {}
    base_by_plugin_id = {}
    for gdir in git_dirs:
        prefix = "" if gdir == "." else gdir.rstrip("/") + "/"
        ls_proc = _git_run(["ls-tree", "-z", "--name-only", resolved_ref, "--", prefix])
        if ls_proc.returncode != 0:
            return fail(f"列出基线目录 {prefix} 失败（{ls_proc.stderr.strip()}）")
        for gpath in sorted(p for p in ls_proc.stdout.split("\0") if p):
            if not gpath.endswith(".yaml"):
                continue
            if os.path.basename(gpath).startswith("_"):
                continue
            show_proc = _git_run(["show", f"{resolved_ref}:{gpath}"])
            if show_proc.returncode != 0:
                return fail(f"读取基线 {resolved_ref}:{gpath} 失败：{show_proc.stderr.strip()}")
            try:
                old_data = yaml.safe_load(show_proc.stdout) or {}
            except Exception as e:
                return fail(f"基线 {resolved_ref}:{gpath} 解析失败：{e}")
            base_by_path[gpath] = old_data
            pid = old_data.get("plugin_id")
            if pid:
                base_by_plugin_id[pid] = (gpath, old_data)

    ok = True
    disk_paths = set()
    disk_pids = set()
    for gdir in git_dirs:
        disk_dir = repo_root if gdir == "." else os.path.join(repo_root, gdir)
        if not os.path.isdir(disk_dir):
            continue
        for fname in sorted(os.listdir(disk_dir)):
            if not fname.endswith(".yaml") or fname.startswith("_"):
                continue
            fpath = os.path.join(disk_dir, fname)
            if not os.path.isfile(fpath):
                continue
            gpath = os.path.relpath(os.path.abspath(fpath), repo_root).replace("\\", "/")
            disk_paths.add(gpath)
            try:
                with open(fpath, encoding="utf-8") as f:
                    ddata = yaml.safe_load(f) or {}
                dpid = ddata.get("plugin_id")
                if dpid:
                    disk_pids.add(dpid)
            except Exception as e:
                ok = fail(f"{fpath}: 解析失败：{e}") and ok

    for bpath, old_data in base_by_path.items():
        if old_data.get("versions") or old_data.get("revocations"):
            old_pid = old_data.get("plugin_id")
            if bpath not in disk_paths and (not old_pid or old_pid not in disk_pids):
                ok = fail(
                    f"{bpath}: 基线中已有版本或撤销记录的插件登记 {old_pid!r} 已被删除"
                    "（不允许删除历史登记，请使用撤销规则）"
                ) and ok

    real_paths = [p for p in paths if not os.path.basename(p).startswith("_")]
    seen_new_pids = {}
    for path in real_paths:
        git_path = os.path.relpath(os.path.abspath(path), repo_root).replace("\\", "/")
        try:
            with open(path, encoding="utf-8") as f:
                new_data = yaml.safe_load(f) or {}
        except Exception as e:
            ok = fail(f"{path}: 比对时解析失败：{e}") and ok
            continue

        new_pid = new_data.get("plugin_id")
        if new_pid:
            if new_pid in seen_new_pids:
                ok = fail(f"{path}: plugin_id {new_pid!r} 与 {seen_new_pids[new_pid]} 重复") and ok
            else:
                seen_new_pids[new_pid] = path

        matched = {}
        if new_pid and new_pid in base_by_plugin_id:
            bpath, bdata = base_by_plugin_id[new_pid]
            matched[bpath] = bdata
        if git_path in base_by_path:
            matched[git_path] = base_by_path[git_path]

        for _bpath, old_data in matched.items():
            ok = _compare_against_baseline(path, old_data, new_data) and ok
    return ok


def main(argv):
    parser = argparse.ArgumentParser(description="登记文件格式与防换包校验")
    parser.add_argument("--no-repack", action="store_true",
                        help="与基线分支比对，锁定已登记版本的身份与整组制品")
    parser.add_argument("--base-ref", default=None,
                        help="防换包比对的基线 Git 引用（默认优先 main，其次 origin/main）")
    parser.add_argument("paths", nargs="*", help="待校验的登记 YAML 文件")
    args = parser.parse_args(argv[1:])
    if not args.paths:
        print("用法：check_registration.py [--no-repack] [--base-ref REF] <登记文件...>",
              file=sys.stderr)
        return 2
    ok = all(check_file(p) for p in args.paths)
    ok = check_revocation_ids(args.paths) and ok
    if args.no_repack:
        ok = check_no_repack(args.paths, base_ref=args.base_ref) and ok
    print("登记文件校验通过" if ok else "登记文件校验失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
