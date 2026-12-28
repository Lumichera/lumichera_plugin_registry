#!/usr/bin/env python3
"""控制侧验包（调用 Lumichera/lumichera_plugins_control 的 verify-release）。

用法：
  python3 scripts/verify_control.py <登记文件.yaml>... \
      --assets-root <fetch 输出目录> --control-dir <控制仓库检出目录> \
      [--base-ref <git 引用>] [--allow-missing-identities]

对每个登记文件、每个版本，调用控制仓库的
`python -m app.cli verify-release`，参数取自登记（插件 ID、Tag、
预期版本、类型、模式、预发布标记、仓库、commit SHA、Release ID），
附件目录与 release-assets.json 取自 fetch_candidate_assets.py 的
输出（<assets-root>/<plugin_id>/<version>/）。

--base-ref（例如 origin/main）给出时，只验相对于该引用新增或
变化的版本。「未变化」的判定是严格的：基线里同一版本必须已批准
（approved=true），且除 approved 这一审批记账字段外，版本条目的
全部字段（tag、commit_sha、release_id、prerelease、mode 与每个
制品的 file/asset_id/download_url/size/sha256/平台/宿主区间）与
插件级 repo、type 都与基线逐字相同——只改下载地址或附件身份而
保留 file/大小/SHA 的改动同样会被验。跳过只适用于已批准且未被
动过的历史版本（例如试点 example-plugin 1.0.0 的 Manifest 缺少
控制侧现行规范要求的 runtime.env_type，需以 1.0.1 重新发布才能
合规；在那之前它作为已批准版本不受新检查追溯）。插件级 name 是
展示元数据、控制侧不使用，不影响本脚本的豁免判定；name 变化会
被登记侧的作用域判定（changed_versions.py）捕获并触发下载与
登记侧验包。

附件身份（--asset-identities）取自 `gh api` 的 Release assets 列表。
调用控制侧验包之前，本脚本先逐个把登记的 asset_id 与 download_url
和 API 附件（按文件名匹配）比对，不符即失败——固定版本的控制侧
verify-release 只把 API 的附件 ID 抄进报告、并不与登记比对，这层
核对补在这里。身份清单取到时用 --require-asset-identities 强制
每个声明附件都有身份条目（防同版本换包）。`gh` 不可用或 API 调用
失败时该版本直接判失败；仅本地运行可用 --allow-missing-identities
降级为不带身份清单运行并打印警告——本地文件复核（大小、SHA-256、
Manifest、平台、可执行位、宿主区间）仍完整执行。

未被豁免的版本缺 release-assets.json 时直接失败（不再跳过）：
缺清单会绕过运行模式、可执行位与宿主兼容性等全部控制侧检查。
任一版本验包失败返回非零退出码。只用标准库 + 控制仓库代码，
无额外依赖。
"""
import json
import os
import subprocess
import sys

try:
    import yaml
except ImportError:
    print("PyYAML 未安装：pip install pyyaml", file=sys.stderr)
    sys.exit(2)


def fetch_identities(repo, release_id, dest):
    """用 gh api 取 Release assets 列表写入 dest；失败返回 False。

    附件可能超过一页（接口默认每页 30 条），用 --paginate 取全量；
    --paginate 的输出是多个 JSON 数组首尾相接，逐个解码后展平合并。
    """
    try:
        proc = subprocess.run(
            ["gh", "api", "--paginate",
             f"repos/{repo}/releases/{release_id}/assets"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"gh api 调用失败（{e}）", file=sys.stderr)
        return False
    if proc.returncode != 0:
        print(f"gh api 取附件列表失败 "
              f"（repos/{repo}/releases/{release_id}/assets）："
              f"{(proc.stderr or '').strip()}", file=sys.stderr)
        return False
    data = []
    decoder = json.JSONDecoder()
    text = proc.stdout.strip()
    idx = 0
    try:
        while idx < len(text):
            doc, end = decoder.raw_decode(text, idx)
            if not isinstance(doc, list):
                raise ValueError("分页文档不是数组")
            data.extend(doc)
            idx = end
            while idx < len(text) and text[idx].isspace():
                idx += 1
    except ValueError:
        print("gh api 返回的附件列表不是合法 JSON", file=sys.stderr)
        return False
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return True


# 豁免判定要比对的插件级字段：plugin_id 本身（改 ID 等于换了一个
# 插件，旧包内 Manifest 的 ID 对不上，绝不能豁免）、repo（Release
# 来源）与 type（--expected-type）；name 是展示元数据、控制侧不用，
# 故不列入——name 变化由登记侧作用域（changed_versions.py）处理。
CONTROL_CONTEXT_KEYS = ("plugin_id", "repo", "type")
# 登记侧作用域（下载 + verify_release + verify_package）要比对的
# 插件级字段：比控制侧多 name（verify_package 会核对登记 name 与
# 包内 Manifest 是否一致）。
ARTIFACT_CONTEXT_KEYS = ("plugin_id", "repo", "type", "name")


def _strip_approval(version):
    """版本条目去掉 approved 审批记账字段后的副本（用于基线比对）。"""
    return {k: v for k, v in (version or {}).items() if k != "approved"}


def version_unchanged(base_data, data, version, context_keys):
    """版本是否可豁免：基线存在、插件级 context 字段全同、基线中同
    版本已批准、且版本条目除 approved 外逐字相同。"""
    if base_data is None:
        return False
    for key in context_keys:
        if base_data.get(key) != data.get(key):
            return False
    ver = str(version.get("version"))
    for base_v in base_data.get("versions") or []:
        if str(base_v.get("version")) == ver:
            return bool(base_v.get("approved")) and \
                _strip_approval(base_v) == _strip_approval(version)
    return False


def load_base_registration(path, base_ref):
    """取 base_ref 中的登记文件内容；文件不存在或读失败返回 None。"""
    if not base_ref:
        return None
    git_path = path
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        if top.returncode == 0 and top.stdout.strip():
            git_path = os.path.relpath(
                os.path.abspath(path), top.stdout.strip()).replace("\\", "/")
    except (OSError, subprocess.SubprocessError):
        git_path = path.replace("\\", "/")
    try:
        proc = subprocess.run(
            ["git", "show", f"{base_ref}:{git_path}"],
            capture_output=True, text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        return yaml.safe_load(proc.stdout) or {}
    except yaml.YAMLError:
        return None


def check_identities(version, identities_path, plugin_id, ver, failures):
    """逐个核对登记的 asset_id / download_url 与 gh api 附件（按文件名
    匹配）。固定版本的控制侧 verify-release 不做这层比对。不符返回
    False（失败已记入 failures）。"""
    try:
        with open(identities_path, encoding="utf-8") as f:
            api_assets = json.load(f)
    except (OSError, ValueError) as e:
        failures.append(f"{plugin_id} {ver}：附件身份清单读取失败（{e}）")
        return False
    by_name = {a.get("name"): a for a in api_assets if isinstance(a, dict)}
    ok = True
    for a in version.get("assets") or []:
        name = a.get("file")
        api = by_name.get(name)
        if api is None:
            failures.append(f"{plugin_id} {ver}：Release 附件中找不到 {name}")
            ok = False
            continue
        if str(api.get("id")) != str(a.get("asset_id")):
            failures.append(
                f"{plugin_id} {ver}：{name} 登记 asset_id "
                f"{a.get('asset_id')} 与 Release 附件 ID {api.get('id')} 不符")
            ok = False
        if api.get("browser_download_url") != a.get("download_url"):
            failures.append(
                f"{plugin_id} {ver}：{name} 登记 download_url 与 Release "
                f"附件地址不符")
            ok = False
    return ok


def verify_version(data, version, assets_root, control_dir, failures,
                   base_data, base_ref, allow_missing_identities=False):
    if base_ref and version_unchanged(base_data, data, version,
                                      CONTROL_CONTEXT_KEYS):
        print(f"SKIP {data.get('plugin_id')} {version.get('version')}："
              f"与 {base_ref} 相比未变化且基线已批准，跳过控制侧验包")
        return
    plugin_id = data.get("plugin_id")
    repo = data.get("repo")
    ver = str(version.get("version"))
    tag = version.get("tag") or f"v{ver}"
    vdir = os.path.join(assets_root, plugin_id, ver)
    ra_path = os.path.join(vdir, "release-assets.json")
    if not os.path.exists(ra_path):
        failures.append(f"{plugin_id} {ver}：缺 release-assets.json，"
                        f"控制侧验包无法进行（候选版本必须提供制品清单）")
        return
    cmd = [sys.executable, "-m", "app.cli", "verify-release",
           "--plugin-id", plugin_id,
           "--release-assets", ra_path,
           "--assets-dir", vdir,
           "--tag", tag,
           "--expected-version", ver,
           "--expected-type", str(data.get("type") or ""),
           "--expected-mode", str(version.get("mode") or ""),
           "--repo", str(repo or ""),
           "--commit-sha", str(version.get("commit_sha") or ""),
           "--release-id", str(version.get("release_id") or ""),
           "--release-url",
           f"https://github.com/{repo}/releases/tag/{tag}",
           "-o", os.path.join(vdir, "control-verify-report.json"),
           "--quiet"]
    if version.get("prerelease"):
        cmd.append("--prerelease")
    else:
        cmd.append("--no-prerelease")
    run_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo_full = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if repo_full and run_id:
        cmd += ["--actions-run-url",
                f"{run_url}/{repo_full}/actions/runs/{run_id}"]
    pr_url = os.environ.get("PR_URL", "")
    if pr_url:
        cmd += ["--approval-pr-url", pr_url]
    identities = os.path.join(vdir, "assets-meta.json")
    if fetch_identities(repo, version.get("release_id"), identities):
        if not check_identities(version, identities, plugin_id, ver,
                                failures):
            return
        cmd += ["--asset-identities", identities,
                "--require-asset-identities"]
    elif allow_missing_identities:
        print(f"::warning::{plugin_id} {ver}：取不到附件身份清单，"
              f"本次不做附件身份核对")
    else:
        failures.append(f"{plugin_id} {ver}：取不到附件身份清单，无法核对 "
                        f"asset_id（本地运行可加 --allow-missing-identities）")
        return
    proc = subprocess.run(cmd, cwd=control_dir)
    if proc.returncode != 0:
        failures.append(f"{plugin_id} {ver}：控制侧验包失败 "
                        f"（报告见 {vdir}/control-verify-report.json）")
    else:
        print(f"OK {plugin_id} {ver}：控制侧验包通过")


def main(argv):
    args = []
    assets_root = None
    control_dir = None
    base_ref = None
    allow_missing_identities = False
    i = 1
    while i < len(argv):
        if argv[i] == "--assets-root":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>] [--allow-missing-identities]", file=sys.stderr)
                return 2
            assets_root = argv[i + 1]
            i += 2
        elif argv[i] == "--control-dir":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>] [--allow-missing-identities]", file=sys.stderr)
                return 2
            control_dir = argv[i + 1]
            i += 2
        elif argv[i] == "--base-ref":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>] [--allow-missing-identities]", file=sys.stderr)
                return 2
            base_ref = argv[i + 1]
            i += 2
        elif argv[i] == "--allow-missing-identities":
            allow_missing_identities = True
            i += 1
        else:
            args.append(argv[i])
            i += 1
    if not args or not assets_root or not control_dir:
        print("用法：verify_control.py <登记文件.yaml>... "
              "--assets-root <目录> --control-dir <目录> "
              "[--base-ref <git 引用>] [--allow-missing-identities]", file=sys.stderr)
        return 2
    # 子进程在 control_dir 里运行 verify-release，附件路径必须用绝对
    # 路径，否则相对路径会被解析到 control_dir 下导致文件不存在。
    assets_root = os.path.abspath(assets_root)
    control_dir = os.path.abspath(control_dir)
    failures = []
    for path in args:
        if os.path.basename(path).startswith("_"):
            print(f"SKIP {path}：模板文件（_ 开头）")
            continue
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        base_data = load_base_registration(path, base_ref)
        for v in data.get("versions") or []:
            verify_version(data, v, assets_root, control_dir, failures,
                           base_data, base_ref, allow_missing_identities)
    if failures:
        print(f"控制侧验包失败（{len(failures)} 项）：", file=sys.stderr)
        for msg in failures:
            print(f"  FAIL: {msg}", file=sys.stderr)
        return 1
    print("控制侧验包完成：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
