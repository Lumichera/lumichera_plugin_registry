#!/usr/bin/env python3
"""下载候选登记指向的 Release 附件，供复核步骤本地校验。

用法：
  python3 scripts/fetch_candidate_assets.py <登记文件.yaml>... --out <目录>
      [--version <版本>]

对每个登记文件、每个版本（--version 给出时只下该版本），把全部制品
从 download_url 下载到 <out>/<plugin_id>/<version>/<file>，并从
https://github.com/<repo>/releases/download/<tag>/release-assets.json
下载 release-assets.json 到同一目录（404 时容忍并警告——旧 Release
可能没有该文件；其它 HTTP 错误则失败）。

任一 ZIP 下载失败（404/其它 HTTP 错误/网络错误）都立即失败并返回
非零退出码。只用标准库 urllib，无额外依赖。

安全：plugin_id、版本号与制品文件名都会拼进本地路径，写入前逐个
校验——含路径分隔符、为 "." / ".." 或为空的一律拒绝并使本次运行
失败（防止登记里的 ../../../ 之类文件名逃出下载目录、覆盖工作区
中随后步骤要执行的脚本）。
"""
import json
import os
import sys
import urllib.error
import urllib.request

try:
    import yaml
except ImportError:
    print("PyYAML 未安装：pip install pyyaml", file=sys.stderr)
    sys.exit(2)

TIMEOUT = 120
UA = {"User-Agent": "lumichera-registry-fetch/1.0"}


def unsafe_component(name):
    """路径组件安全检查：空、"." / ".."、含 / 或 \\、绝对路径都算不安全。"""
    if name is None:
        return True
    s = str(name)
    return (not s or s in (".", "..") or "/" in s or "\\" in s
            or os.path.isabs(s))


def download(url, dest):
    """下载 url 到 dest；失败抛 RuntimeError（含 HTTP 状态）。"""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"下载 {url} 失败：HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"下载 {url} 失败：{e}") from e
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)
    return len(data)


def fetch_registration(path, out_dir, failures, only_version=None):
    if os.path.basename(path).startswith("_"):
        print(f"SKIP {path}：模板文件（_ 开头），不下载")
        return 0
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    plugin_id = data.get("plugin_id")
    repo = data.get("repo")
    if not plugin_id or not repo:
        print(f"SKIP {path}：缺少 plugin_id 或 repo", file=sys.stderr)
        return 0
    if unsafe_component(plugin_id):
        failures.append(f"{path}：plugin_id {plugin_id!r} 不是安全的路径组件")
        return 0
    fetched = 0
    for v in data.get("versions") or []:
        version = str(v.get("version"))
        if only_version is not None and version != only_version:
            continue
        if unsafe_component(version):
            failures.append(f"{plugin_id} {version}：版本号不是安全的路径组件")
            continue
        tag = v.get("tag") or f"v{version}"
        vdir = os.path.join(out_dir, plugin_id, version)
        for a in v.get("assets") or []:
            name = a.get("file")
            url = a.get("download_url")
            if not name or not url:
                failures.append(f"{plugin_id} {version}：制品缺少 file 或 download_url")
                continue
            if unsafe_component(name):
                failures.append(f"{plugin_id} {version}：制品文件名 {name!r} "
                                f"不是安全的路径组件，拒绝下载")
                continue
            dest = os.path.join(vdir, name)
            try:
                size = download(url, dest)
            except RuntimeError as e:
                failures.append(f"{plugin_id} {version} {name}：{e}")
                continue
            print(f"OK {plugin_id} {version} {name}：{size} 字节 <- {url}")
            fetched += 1
        # release-assets.json：404 容忍（旧 Release 可能没有），其它错误失败
        ra_url = (f"https://github.com/{repo}/releases/download/"
                  f"{tag}/release-assets.json")
        ra_dest = os.path.join(vdir, "release-assets.json")
        req = urllib.request.Request(ra_url, headers=UA)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                print(f"WARN {plugin_id} {version}：release-assets.json 不存在"
                      f"（{tag} 无此附件，跳过清单比对）")
                continue
            failures.append(f"{plugin_id} {version}：下载 release-assets.json "
                            f"失败：HTTP {e.code}")
            continue
        except urllib.error.URLError as e:
            failures.append(f"{plugin_id} {version}：下载 release-assets.json "
                            f"失败：{e.reason}")
            continue
        except (TimeoutError, OSError) as e:
            failures.append(f"{plugin_id} {version}：下载 release-assets.json "
                            f"失败：{e}")
            continue
        os.makedirs(vdir, exist_ok=True)
        with open(ra_dest, "wb") as f:
            f.write(raw)
        # 旧格式兼容：顶层数组是旧版清单，改写为 V1 对象
        # {schema_version: 1, artifacts: [...]} 再保存，供下游
        # lumichera_plugins_control 的 verify-release 使用（它只认 V1
        # 对象）；本仓库自己的 verify_release.py 两种格式都认，改写无害。
        # 注意字段名翻译：旧格式用 min/max_service_version，旧版控制侧
        # 解析器只认 min/max_nas_version——不翻译的话非空宿主区间会
        # 被当成无界，兼容性检查失真。
        # 仅旧顶层数组会被翻译；已是 V1 对象的 release-assets.json 保持
        # 原样。validate.yml 当前固定的控制仓库提交 f184c71 仍只认旧字段名
        # 且允许缺少 protocol_version，新字段与新校验由本仓库脚本强制补位，
        # 待控制侧升级后再移除这里的旧字段翻译兼容层。
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            parsed = None
        if isinstance(parsed, list):
            print(f"WARN {plugin_id} {version}：release-assets.json 为旧版"
                  f"数组格式，已就地规范化为 V1 对象供验包使用")
            artifacts = []
            for rec in parsed:
                if isinstance(rec, dict):
                    rec = dict(rec)
                    for old, new in (("min_service_version", "min_nas_version"),
                                     ("max_service_version", "max_nas_version")):
                        if old in rec:
                            rec.setdefault(new, rec.pop(old))
                            rec.pop(old, None)
                artifacts.append(rec)
            with open(ra_dest, "w", encoding="utf-8") as f:
                json.dump({"schema_version": 1, "artifacts": artifacts}, f,
                          ensure_ascii=False, indent=2)
        print(f"OK {plugin_id} {version} release-assets.json：{len(raw)} 字节")
        fetched += 1
    return fetched


def main(argv):
    args = []
    out_dir = None
    only_version = None
    usage = ("用法：fetch_candidate_assets.py <登记文件.yaml>... "
             "--out <目录> [--version <版本>]")
    i = 1
    while i < len(argv):
        if argv[i] == "--out":
            if i + 1 >= len(argv):
                print(usage, file=sys.stderr)
                return 2
            out_dir = argv[i + 1]
            i += 2
        elif argv[i] == "--version":
            if i + 1 >= len(argv):
                print(usage, file=sys.stderr)
                return 2
            only_version = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if not args or not out_dir:
        print(usage, file=sys.stderr)
        return 2
    failures = []
    total = 0
    for path in args:
        total += fetch_registration(path, out_dir, failures, only_version)
    if failures:
        print(f"下载失败（{len(failures)} 项）：", file=sys.stderr)
        for msg in failures:
            print(f"  FAIL: {msg}", file=sys.stderr)
        return 1
    print(f"下载完成：{total} 个文件 -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
