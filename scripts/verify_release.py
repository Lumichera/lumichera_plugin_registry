#!/usr/bin/env python3
"""Release 制品复核（签名/审批前的 Registry 侧检查）。

用法：
  python3 scripts/verify_release.py <登记文件.yaml> <已下载附件目录> [--version <版本>]

  --version 只复核该版本（validate.yml 按每版本目录调用时用；不传则
  复核登记中全部版本，行为与原来一致）。

检查（总修订计划 §2.1）：
- 登记中每个制品在目录里有同名文件，实际字节数与 SHA-256 与登记一致；
- 文件是可打开的 ZIP，容量/条目数/路径安全合规（无重复、无绝对路径/
  路径穿越、无符号链接、<=512 MiB/10,000 项）；
- release-assets.json 在登记含版本时必须在目录中（缺失记入 problems
  ——候选版本缺清单会绕过全部兼容性核对；无版本的身份登记无制品
  可验，不要求），逐条与登记比对（file/os/arch/区间）。
  支持两种清单格式：旧格式（顶层数组，字段 min/max_service_version）与
  插件规范 V1（顶层对象 {schema_version: 1, artifacts: [...]}）；V1 区间
  优先采用新版 min/max_service_version（存在即用），缺失时回退旧字段
  min/max_nas_version，空字符串表示无界；映射到登记的
  min/max_service_version 比对。格式不合法时记入 problems，不崩溃。
  本脚本不新增 Manifest 语义校验，保持历史已批准版本可通过 verify-assets。

包内检查（ZIP 内 Manifest 的 ID/版本/模式、图标、Unix 可执行位）由
Lumichera/lumichera_plugins_control 的 verify-release 负责（复用其
manifest/artifacts/semver/icons 校验，无数据库与旧后台密钥依赖），
validate.yml 中另一步调用；登记侧的 Manifest 与登记一致性由
scripts/verify_package.py 核对。本脚本不重复实现包内检查，
validate.yml 中两步都必须通过。失败返回非零退出码并输出 JSON 结果。
"""
import hashlib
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


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv):
    only_version = None
    args = []
    i = 1
    while i < len(argv):
        if argv[i] == "--version":
            if i + 1 >= len(argv):
                print("用法：verify_release.py <登记文件.yaml> <附件目录> "
                      "[--version <版本>]", file=sys.stderr)
                return 2
            only_version = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) != 2:
        print("用法：verify_release.py <登记文件.yaml> <附件目录> "
              "[--version <版本>]", file=sys.stderr)
        return 2
    reg_path, asset_dir = args[0], args[1]
    with open(reg_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    problems = []
    checked = 0

    declared = {}
    records = None
    ra_path = os.path.join(asset_dir, "release-assets.json")
    if os.path.exists(ra_path):
        with open(ra_path, encoding="utf-8") as f:
            raw = json.load(f)
        records = None
        is_v1 = False
        if isinstance(raw, list):
            records = raw  # 旧格式：顶层数组，字段 min/max_service_version
        elif isinstance(raw, dict):
            # 插件规范 V1：{schema_version: 1, artifacts: [...]}。
            # 区间字段优先采用新版 min/max_service_version（存在即用），
            # 缺失时回退旧字段 min/max_nas_version。
            is_v1 = True
            if not rules.is_strict_int(raw.get("schema_version")) or raw.get("schema_version") != 1:
                problems.append(
                    f"release-assets.json: schema_version 必须是 1（实际 {raw.get('schema_version')!r}）")
            records = raw.get("artifacts")
            if not isinstance(records, list):
                problems.append("release-assets.json: artifacts 必须是数组")
                records = None
        else:
            problems.append("release-assets.json: 顶层必须是数组（旧格式）或对象（V1）")
        for rec in records or []:
            if not isinstance(rec, dict) or not isinstance(rec.get("file"), str) or not rec.get("file"):
                problems.append(f"release-assets.json: 清单条目不合法：{rec!r}")
                continue
            if rec["file"] in declared:
                problems.append(f"release-assets.json: 文件 {rec['file']} 重复声明")
            norm = {"os": rec.get("os"), "arch": rec.get("arch")}
            if norm["os"] is not None and not isinstance(norm["os"], str):
                problems.append(f"release-assets.json: {rec['file']} 的 os 必须是字符串")
            if norm["arch"] is not None and not isinstance(norm["arch"], str):
                problems.append(f"release-assets.json: {rec['file']} 的 arch 必须是字符串")
            for reg_field, old_field in (
                ("min_service_version", "min_nas_version"),
                ("max_service_version", "max_nas_version"),
            ):
                val = rules.resolve_release_bound(
                    rec, reg_field, old_field, v1=is_v1
                )
                if val not in (None, ""):
                    if not isinstance(val, str):
                        problems.append(
                            f"release-assets.json: {rec['file']} 的 {reg_field} 必须是字符串")
                    elif rules.parse_strict_semver(val) is None:
                        problems.append(
                            f"release-assets.json: {rec['file']} 的 {reg_field}={val!r} 不是严格 SemVer")
                norm[reg_field] = val if val not in ("",) else None
            declared[rec["file"]] = norm

    versions = data.get("versions") or []
    if only_version is not None:
        versions = [v for v in versions
                    if str(v.get("version")) == only_version]
        if not versions:
            problems.append(f"登记中无版本 {only_version}")
    if versions and not os.path.exists(ra_path):
        # 只对有版本的登记要求清单：无版本登记是身份登记（如 PR #12
        # 的初始状态），没有制品可验；tuf_publish.py 的 verify-assets
        # 对每个登记都调用本脚本，无版本登记缺清单不应阻断签名发布。
        problems.append("release-assets.json: 缺失（候选版本必须提供制品清单）")
    for v in versions:
        for a in v.get("assets") or []:
            name = a.get("file")
            path = os.path.join(asset_dir, name or "")
            checked += 1
            if not os.path.exists(path):
                problems.append(f"{name}: 附件缺失")
                continue
            size = os.path.getsize(path)
            if size != a.get("size"):
                problems.append(f"{name}: 实际大小 {size} != 登记 {a.get('size')}")
            digest = sha256_of(path)
            if digest != a.get("sha256"):
                problems.append(f"{name}: SHA-256 不符（实际 {digest}）")
            if not zipfile.is_zipfile(path):
                problems.append(f"{name}: 不是合法 ZIP")
                continue
            try:
                with zipfile.ZipFile(path) as z:
                    for p in rules.zip_safety_problems(z, compressed_size=size):
                        problems.append(f"{name}: {p}")
            except zipfile.BadZipFile:
                problems.append(f"{name}: 不是合法 ZIP")
                continue
            if records is not None:
                rec = declared.get(name)
                if rec is None:
                    problems.append(f"{name}: release-assets.json 未声明")
                else:
                    for field in ("os", "arch", "min_service_version", "max_service_version"):
                        if (rec.get(field) or None) != (a.get(field) or None):
                            problems.append(
                                f"{name}: release-assets.json 的 {field} 与登记不符")
    result = {"plugin_id": data.get("plugin_id"), "checked": checked,
              "ok": not problems, "problems": problems}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
