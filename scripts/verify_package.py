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

检查（最新插件开发指南 2026-12-18 / 总修订计划 §2.1；复用
scripts/registry_rules.py 的共享规则）：
- 每个版本每个制品 ZIP 能打开，根部有 manifest.json，ZIP 结构/容量安全
  （<=512 MiB、<=10,000 项、无符号链接/路径穿越/重名条目）；
- Manifest 语义自校验：schema_version==1、kind=="expand"、
  protocol_version=="1"、type/mode 配对、name <=32 UTF-8 字节、
  Storage 字段/runtime/health/config_schema/兼容区间、图标 PNG 规范；
- Manifest 的 id / version / mode / type / name 与登记一致；
- Manifest 的 Storage 版本级字段（storage_type、storage_protocol_version、
  transport）与登记一致；同版本多个 ZIP 的上述字段与图标 SHA-256 一致；
- 制品兼容范围不超出包内 compatibility；声明 transport 时每条制品
  min_service_version 非空、>=1.5.0 且与包内 compatibility 下界语义相等；
- Manifest 声明的图标文件（icon 字段，若有）在 ZIP 内存在；
  无 icon 声明时，若 ZIP 根部有 icon.png 也按规范校验；
- 历史 example-plugin 1.0.0 仅按精确指纹豁免类型↔模式规则。

输出与 verify_release.py 同格式的 JSON 结果，任一问题返回非零退出码。
"""
import json
import os
import sys
import zipfile

try:
    import yaml
except ImportError:
    print(json.dumps({"ok": False, "error": "PyYAML 未安装"}))
    sys.exit(2)

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import registry_rules as rules

SEMVER = rules.STRICT_SEMVER_RE


def _validate_with_info(data, *, plugin_id, version, reg_type, reg_name,
                        reg_mode, legacy_exempt=False):
    try:
        return rules.validate_package_zip(
            data,
            plugin_id=plugin_id,
            version=version,
            reg_type=reg_type,
            reg_name=reg_name,
            reg_mode=reg_mode,
            legacy_exempt=legacy_exempt,
        )
    except rules.RegistryRuleError as e:
        raise RuntimeError(str(e)) from e


def validate_package_zip(data, *, plugin_id, version, reg_type, reg_name,
                         reg_mode, legacy_exempt=False):
    """核对 ZIP 内 Manifest 与登记；返回 (manifest, zip 原始条目名列表)。"""
    manifest, info = _validate_with_info(
        data,
        plugin_id=plugin_id,
        version=version,
        reg_type=reg_type,
        reg_name=reg_name,
        reg_mode=reg_mode,
        legacy_exempt=legacy_exempt,
    )
    return manifest, info["names"]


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
        if not isinstance(v, dict):
            problems.append("版本条目不是映射")
            continue
        raw_ver = v.get("version")
        version = raw_ver if isinstance(raw_ver, str) else str(raw_ver)
        if not isinstance(raw_ver, str) or not SEMVER.fullmatch(version):
            problems.append(f"{version}：不是严格 SemVer（含 +build 或格式非法）")
            continue
        legacy_exempt = rules.is_legacy_exempt(
            plugin_id, version, v, v.get("assets"), reg_type=reg_type
        )
        reg_meta, reg_meta_problems = rules.normalize_registration_storage(v)
        for msg in reg_meta_problems:
            problems.append(f"{version}：{msg}")
        version_infos = []
        vdir = resolve_version_dir(asset_dir, version)
        for a in v.get("assets") or []:
            if not isinstance(a, dict):
                problems.append(f"{version}：制品条目不是映射")
                continue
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
                manifest, info = _validate_with_info(
                    blob, plugin_id=plugin_id, version=version,
                    reg_type=reg_type, reg_name=reg_name,
                    reg_mode=v.get("mode"), legacy_exempt=legacy_exempt)
            except (RuntimeError, ValueError, KeyError) as e:
                problems.append(f"{name}：{e}")
                continue
            version_infos.append((name, info))
            if manifest.get("mode") != v.get("mode"):
                problems.append(
                    f"{name}：manifest mode {manifest.get('mode')!r} "
                    f"!= 登记 mode {v.get('mode')!r}")
            if reg_type == "Storage":
                manifest_meta = {
                    "storage_type": info.get("storage_type"),
                    "storage_protocol_version": info.get("storage_protocol_version"),
                    "transport": info.get("transport"),
                }
                diff = rules.first_storage_diff(manifest_meta, reg_meta)
                if diff:
                    problems.append(
                        f"{name}：manifest Storage 字段与登记不一致（{diff}）")
            has_transport = info.get("transport") is not None
            for p in rules.check_artifact_range(
                a.get("min_service_version"),
                a.get("max_service_version"),
                info.get("compatibility") or {},
                has_transport=has_transport,
                label=f"{name} ",
            ):
                problems.append(f"{version}：{p}")
        if len(version_infos) > 1:
            base_name, base_info = version_infos[0]
            for other_name, other_info in version_infos[1:]:
                for key in (
                    "id", "type", "version", "mode", "schema_version",
                    "protocol_version", "name", "storage_type",
                    "storage_protocol_version", "transport", "icon_sha256",
                ):
                    if base_info.get(key) != other_info.get(key):
                        problems.append(
                            f"{version}：{other_name} 与 {base_name} 的 {key} 不一致"
                        )
    result = {"plugin_id": plugin_id, "checked": checked,
              "ok": not problems, "problems": problems}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
