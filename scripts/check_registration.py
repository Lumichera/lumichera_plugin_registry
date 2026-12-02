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
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    print("PyYAML 未安装：pip install pyyaml", file=sys.stderr)
    sys.exit(2)

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ASSET_FIELDS = ("file", "asset_id", "sha256", "size", "download_url",
                "os", "arch", "min_service_version", "max_service_version")


def fail(msg):
    print(f"FAIL: {msg}", file=sys.stderr)
    return False


def parse_semver(s):
    """返回 (major, minor, patch) 元组；非法返回 None。"""
    m = re.match(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$", str(s or ""))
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


def check_file(path):
    ok = True
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except Exception as e:
        return fail(f"{path}: 解析失败：{e}")
    if not isinstance(data, dict):
        return fail(f"{path}: 顶层不是映射")
    for field in ("plugin_id", "repo", "schema_version", "versions", "type", "name"):
        if field not in data:
            ok = fail(f"{path}: 缺少字段 {field}") and ok
    if data.get("schema_version") != 1:
        ok = fail(f"{path}: schema_version 必须是 1") and ok
    if not str(data.get("type") or "").strip():
        ok = fail(f"{path}: type 必须是非空字符串（服务端支持的公开扩展类型）") and ok
    if not str(data.get("name") or "").strip():
        ok = fail(f"{path}: name 必须是非空字符串") and ok
    versions = data.get("versions") or []
    seen = {}
    for v in versions:
        ver = str(v.get("version", ""))
        m = SEMVER.match(ver)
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
        if v.get("mode") not in ("managed", "external"):
            ok = fail(f"{path}: {ver} 的 mode 必须是 managed 或 external") and ok
        assets = v.get("assets") or []
        if not assets:
            ok = fail(f"{path}: {ver} 没有制品") and ok
        files = [a.get("file") for a in assets]
        if len(files) != len(set(files)):
            ok = fail(f"{path}: {ver} 的制品 file 重复（必须唯一匹配附件）") and ok
        for a in assets:
            if not SHA256.match(str(a.get("sha256", ""))):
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
        key = (ver, tuple(sorted(
            (a.get("file"), a.get("sha256")) for a in assets)))
        if ver in seen and seen[ver] != key:
            ok = fail(f"{path}: 版本 {ver} 出现两次且制品不一致（拒绝覆盖）") and ok
        seen[ver] = key
    return ok


def check_no_repack(paths):
    """与 main 分支上的登记比对：同一版本 SHA-256 变化即失败。"""
    ok = True
    for path in paths:
        try:
            old = subprocess.run(
                ["git", "show", f"main:{path}"],
                capture_output=True, text=True, check=True).stdout
        except subprocess.CalledProcessError:
            continue  # main 上还没有这个文件，不比对
        try:
            old_data = yaml.safe_load(old) or {}
            with open(path, encoding="utf-8") as f:
                new_data = yaml.safe_load(f) or {}
        except Exception as e:
            return fail(f"{path}: 比对时解析失败：{e}")
        old_versions = {}
        for v in old_data.get("versions") or []:
            for a in v.get("assets") or []:
                old_versions[(str(v.get("version")), a.get("file"))] = a.get("sha256")
        for v in new_data.get("versions") or []:
            for a in v.get("assets") or []:
                key = (str(v.get("version")), a.get("file"))
                if key in old_versions and old_versions[key] != a.get("sha256"):
                    ok = fail(f"{path}: 版本 {key[0]} 的 {key[1]} SHA-256 变了（同版本换包，拒绝覆盖）") and ok
    return ok


def main(argv):
    no_repack = "--no-repack" in argv
    paths = [a for a in argv[1:] if not a.startswith("--")]
    if not paths:
        print("用法：check_registration.py [--no-repack] <登记文件...>", file=sys.stderr)
        return 2
    ok = all(check_file(p) for p in paths)
    if no_repack:
        ok = check_no_repack(paths) and ok
    print("登记文件校验通过" if ok else "登记文件校验失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
