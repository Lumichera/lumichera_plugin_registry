#!/usr/bin/env python3
"""登记文件格式校验（候选 PR 检查用）。

用法：
  python3 scripts/check_registration.py registry/plugins/*.yaml
  python3 scripts/check_registration.py --no-repack registry/plugins/*.yaml

规则（依据总修订计划 §2.1、运维方案）：
- 必填字段齐全；schema_version == 1。
- version 是 SemVer，禁止 `+build` 元数据；tag 必须恰为 `v<version>`
  （与包内 manifest.version 的一致性由验包步骤核对）。
- 预发布后缀与登记的 prerelease 标记必须相符。
- 制品字段与 release-assets.json 对齐：file、os、arch、min_service_version、
  max_service_version 必须显式声明（空值 = 无界）；file 在同一版本内唯一。
- 拒绝 os=any 搭配具体 arch；mode=managed 的制品 os 必须是具体平台
  （external 经 Manifest 兼容性核对后可用 any/any）。
- 同一插件同一版本同一 (os, arch) 的宿主闭区间不得交叠（含端点）。
- 同一版本只批准一组固定制品：同版本重复出现且制品不一致 -> 失败。
- --no-repack：与 main 分支已登记的同一版本比对，任一制品 SHA-256
  变化 -> 失败（拒绝覆盖；修正附件必须发新版本）。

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

_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(
    rf"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    rf"(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?"
    rf"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z",
    re.ASCII,
)
SHA256 = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)
ASSET_FIELDS = ("file", "asset_id", "sha256", "size", "download_url",
                "os", "arch", "min_service_version", "max_service_version")


def fail(msg):
    print(f"FAIL: {msg}", file=sys.stderr)
    return False


def parse_semver(s):
    """返回 (major, minor, patch) 元组；非法返回 None。"""
    m = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", str(s or ""), re.ASCII)
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def interval_overlaps(assets):
    """同 (os, arch) 分组内闭区间 [min, max] 是否交叠（含端点）。

    空边界表示无界：min 缺省 0.0.0，max 缺省无穷。
    """
    groups = {}
    for a in assets:
        groups.setdefault((a.get("os"), a.get("arch")), []).append(a)
    for key, items in groups.items():
        spans = []
        for a in items:
            lo = parse_semver(a.get("min_service_version")) or (0, 0, 0)
            hi = parse_semver(a.get("max_service_version")) or (float("inf"),) * 3
            spans.append((lo, hi, a.get("file")))
        spans.sort(key=lambda x: x[0])
        for i in range(1, len(spans)):
            if spans[i - 1][1] >= spans[i][0]:  # 闭区间：相接也算交叠
                return key, spans[i - 1][2], spans[i][2]
    return None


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
    if data.get("schema_version") != 1:
        ok = fail(f"{path}: schema_version 必须是 1") and ok
    reg_type = data.get("type")
    if not isinstance(reg_type, str) or not reg_type.strip() or reg_type != reg_type.strip():
        ok = fail(f"{path}: type 必须是不含首尾空白的非空字符串（服务端支持的公开扩展类型）") and ok
    reg_name = data.get("name")
    if not isinstance(reg_name, str) or not reg_name.strip() or reg_name != reg_name.strip():
        ok = fail(f"{path}: name 必须是不含首尾空白的非空字符串") and ok
    versions = data.get("versions") or []
    if not isinstance(versions, list):
        ok = fail(f"{path}: versions 必须是列表") and ok
        versions = []
    seen = {}
    for v in versions:
        if not isinstance(v, dict):
            ok = fail(f"{path}: 版本条目必须是映射") and ok
            continue
        ver = str(v.get("version", ""))
        m = SEMVER.fullmatch(ver)
        if not m:
            ok = fail(f"{path}: 版本 {ver!r} 不是 SemVer") and ok
            continue
        if m.group(5):
            ok = fail(f"{path}: 版本 {ver} 含 +build 元数据，新 Registry 拒绝") and ok
        has_prerelease = m.group(4) is not None
        if bool(v.get("prerelease")) != has_prerelease:
            ok = fail(f"{path}: 版本 {ver} 的预发布后缀与 prerelease 标记不符") and ok
        tag = str(v.get("tag", ""))
        if tag != f"v{ver}":
            ok = fail(f"{path}: {ver} 的 tag {tag!r} 与版本不一致（应为 v{ver}）") and ok
        if not v.get("commit_sha"):
            ok = fail(f"{path}: {ver} 缺少 commit_sha") and ok
        if "release_id" not in v or v.get("release_id") is None:
            ok = fail(f"{path}: {ver} 缺少 release_id") and ok
        if v.get("mode") not in ("managed", "external"):
            ok = fail(f"{path}: {ver} 的 mode 必须是 managed 或 external") and ok
        assets = v.get("assets") or []
        if not assets:
            ok = fail(f"{path}: {ver} 没有制品") and ok
        files = [a.get("file") for a in assets]
        if len(files) != len(set(files)):
            ok = fail(f"{path}: {ver} 的制品 file 重复（必须唯一匹配附件）") and ok
        for a in assets:
            if not SHA256.fullmatch(str(a.get("sha256", ""))):
                ok = fail(f"{path}: {ver} 制品 {a.get('file')} 的 sha256 不是 64 位十六进制") and ok
            for field in ASSET_FIELDS:
                if field not in a:
                    ok = fail(f"{path}: {ver} 制品缺少字段 {field}（空边界也要显式声明）") and ok
            if a.get("os") == "any" and a.get("arch") not in ("any", None):
                ok = fail(f"{path}: {ver} 制品 {a.get('file')} 是 os=any 搭配具体 arch，拒绝") and ok
            if v.get("mode") == "managed" and a.get("os") in ("any", None):
                ok = fail(f"{path}: {ver} 是 managed 制品，必须指定具体 os（{a.get('file')}）") and ok
            for bound in ("min_service_version", "max_service_version"):
                val = a.get(bound)
                if val not in (None, "") and parse_semver(val) is None:
                    ok = fail(f"{path}: {ver} 制品 {a.get('file')} 的 {bound}={val!r} 不是合法版本") and ok
        overlap = interval_overlaps(assets)
        if overlap:
            key, f1, f2 = overlap
            ok = fail(f"{path}: {ver} 平台 {key} 的宿主闭区间交叠：{f1} 与 {f2}") and ok
        if ver in seen:
            ok = fail(f"{path}: 版本 {ver} 重复出现（同一版本只允许一组固定制品）") and ok
        seen[ver] = True

    revocations = data.get("revocations")
    revocation_ids = set()
    if revocations is not None:
        if not isinstance(revocations, list):
            ok = fail(f"{path}: revocations 必须是列表") and ok
        else:
            for rule in revocations:
                if not isinstance(rule, dict):
                    ok = fail(f"{path}: revocations 条目必须是映射") and ok
                    continue
                if "lifts" in rule:
                    ok = fail(f"{path}: 撤销规则不支持 lifts 字段，请改用顶层 revocation_releases 列表") and ok
                rid = rule.get("id")
                if not isinstance(rid, str) or not rid.strip():
                    ok = fail(f"{path}: 撤销规则缺少非空字符串 id") and ok
                elif rid in revocation_ids:
                    ok = fail(f"{path}: 撤销规则 id {rid!r} 重复") and ok
                else:
                    revocation_ids.add(rid)
                scope = rule.get("scope")
                if scope not in ("plugin", "version", "sha256"):
                    ok = fail(f"{path}: 撤销规则 {rid!r} 的 scope 必须是 plugin / version / sha256") and ok
                elif scope == "version" and not str(rule.get("version_range") or "").strip():
                    ok = fail(f"{path}: 撤销规则 {rid!r} (scope=version) 缺少 version_range") and ok
                elif scope == "sha256" and not SHA256.fullmatch(str(rule.get("sha256", ""))):
                    ok = fail(f"{path}: 撤销规则 {rid!r} (scope=sha256) 的 sha256 不是 64 位十六进制") and ok

    rev_releases = data.get("revocation_releases")
    if rev_releases is not None:
        if not isinstance(rev_releases, list):
            ok = fail(f"{path}: revocation_releases 必须是列表") and ok
        else:
            seen_rel = set()
            for rid in rev_releases:
                if not isinstance(rid, str) or not rid.strip():
                    ok = fail(f"{path}: revocation_releases 条目必须是非空字符串") and ok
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
    if args.no_repack:
        ok = check_no_repack(args.paths, base_ref=args.base_ref) and ok
    print("登记文件校验通过" if ok else "登记文件校验失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
