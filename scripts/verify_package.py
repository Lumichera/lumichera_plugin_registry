#!/usr/bin/env python3
"""包内验包（候选 PR 检查用，登记侧检查）。

用法：
  python3 scripts/verify_package.py <登记文件.yaml> <附件目录> [--version <版本>]

  --version 只验该版本（validate.yml 按每版本目录调用时用；不传则
  验登记中全部版本，行为与原来一致）。

本脚本是登记侧的验包：核对 ZIP 内 Manifest 与登记文件是否一致。
Lumichera/lumichera_plugins_control 的 verify-release（validate.yml
中另一步调用）是控制侧的验包：复核 release-assets.json、平台组合、
Unix 可执行位与宿主区间。两步都必须通过。

附件目录是 fetch_candidate_assets.py 的输出布局，可接受两种形式：
- 每版本目录：<out>/<plugin_id>/<version>/（内含该版本制品 ZIP）；
- 直接放制品 ZIP 的目录（与 verify_release.py 同一种调用方式）。

检查（总修订计划 §2.1；Manifest 核对逻辑与 scripts/discover.py 的
validate_package_zip 完全一致，另加两项）：
- 每个版本每个制品 ZIP 能打开，根部有 manifest.json；
- Manifest 的 id / version / mode / type / name 与登记一致，
  schema_version == 1（discover.py 原逻辑）；
- Manifest 的 mode 还须等于该版本登记的 mode；
- version 是严格 SemVer（禁止 +build 元数据）；
- Manifest 声明的图标文件（icon 字段，若有）在 ZIP 内存在；
  无 icon 声明时，若 ZIP 根部有 icon.png 也视为图标存在（不强制）。

输出与 verify_release.py 同格式的 JSON 结果，任一问题返回非零退出码。
"""
import io
import json
import os
import re
import sys
import zipfile

try:
    import yaml
except ImportError:
    print(json.dumps({"ok": False, "error": "PyYAML 未安装"}))
    sys.exit(2)

_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(
    rf"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    rf"(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?\Z",
    re.ASCII,
)


def validate_package_zip(data, *, plugin_id, version, reg_type, reg_name,
                         reg_mode):
    """核对 ZIP 内 Manifest 与登记（与 discover.py 同逻辑，另核 mode 一致）。

    data 为 ZIP 字节；返回解析后的 manifest dict；不一致抛 RuntimeError。
    """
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
    return manifest, names


def resolve_version_dir(asset_dir, version):
    """附件目录可能是每版本目录，也可能直接放 ZIP：两者都接受。"""
    sub = os.path.join(asset_dir, version)
    if os.path.isdir(sub):
        return sub
    return asset_dir


def main(argv):
    only_version = None
    args = []
    i = 1
    while i < len(argv):
        if argv[i] == "--version":
            if i + 1 >= len(argv):
                print("用法：verify_package.py <登记文件.yaml> <附件目录> "
                      "[--version <版本>]", file=sys.stderr)
                return 2
            only_version = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) != 2:
        print("用法：verify_package.py <登记文件.yaml> <附件目录> "
              "[--version <版本>]", file=sys.stderr)
        return 2
    reg_path, asset_dir = args[0], args[1]
    with open(reg_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    plugin_id = data.get("plugin_id")
    reg_type = data.get("type")
    reg_name = data.get("name")
    problems = []
    checked = 0

    versions = data.get("versions") or []
    if only_version is not None:
        versions = [v for v in versions
                    if str(v.get("version")) == only_version]
        if not versions:
            problems.append(f"登记中无版本 {only_version}")
    for v in versions:
        version = str(v.get("version"))
        if not SEMVER.fullmatch(version):
            problems.append(f"{version}：不是严格 SemVer（含 +build 或格式非法）")
            continue
        vdir = resolve_version_dir(asset_dir, version)
        for a in v.get("assets") or []:
            name = a.get("file")
            path = os.path.join(vdir, name or "")
            checked += 1
            if not os.path.exists(path):
                problems.append(f"{name}：附件缺失（{vdir} 中无此文件）")
                continue
            try:
                with open(path, "rb") as f:
                    blob = f.read()
            except OSError as e:
                problems.append(f"{name}：无法读取：{e}")
                continue
            if not zipfile.is_zipfile(path):
                problems.append(f"{name}：不是合法 ZIP")
                continue
            try:
                manifest, names = validate_package_zip(
                    blob, plugin_id=plugin_id, version=version,
                    reg_type=reg_type, reg_name=reg_name,
                    reg_mode=v.get("mode"))
            except (RuntimeError, ValueError, KeyError) as e:
                problems.append(f"{name}：{e}")
                continue
            if manifest.get("mode") != v.get("mode"):
                problems.append(
                    f"{name}：manifest mode {manifest.get('mode')!r} "
                    f"!= 登记 mode {v.get('mode')!r}")
            icon = manifest.get("icon")
            if icon:
                if icon not in names:
                    problems.append(
                        f"{name}：manifest 声明的图标 {icon!r} 不在 ZIP 内")
    result = {"plugin_id": plugin_id, "checked": checked,
              "ok": not problems, "problems": problems}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
