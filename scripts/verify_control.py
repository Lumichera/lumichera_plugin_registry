#!/usr/bin/env python3
"""控制侧验包（调用 Lumichera/lumichera_plugins_control 的 verify-release）。

用法：
  python3 scripts/verify_control.py <登记文件.yaml>... \
      --assets-root <fetch 输出目录> --control-dir <控制仓库检出目录> \
      [--base-ref <git 引用>]

对每个登记文件、每个版本，调用控制仓库的
`python -m app.cli verify-release`，参数取自登记（插件 ID、Tag、
预期版本、类型、模式、预发布标记、仓库、commit SHA、Release ID），
附件目录与 release-assets.json 取自 fetch_candidate_assets.py 的
输出（<assets-root>/<plugin_id>/<version>/）。

--base-ref（例如 origin/main）给出时，只验相对于该引用新增或
变化的版本：已在基线中且制品（file/sha256/size）完全相同的版本
直接跳过——候选检查只负责本次改动，不对已批准的历史版本重新
追溯（例如试点 example-plugin 1.0.0 的 Manifest 缺少控制侧现行
规范要求的 runtime.env_type，需以 1.0.1 重新发布才能合规；在那
之前它作为已批准版本不受新检查追溯）。

附件身份（--asset-identities）取自 `gh api` 的 Release assets 列表，
用 --require-asset-identities 强制每个声明附件都有身份条目，把登记
的 asset_id 与真实 Release 附件对上（防同版本换包）。`gh` 不可用
或 API 调用失败时降级为不带身份清单运行并打印警告——本地文件复核
（大小、SHA-256、Manifest、平台、可执行位、宿主区间）仍完整执行。

某版本缺 release-assets.json 时跳过该版本并警告（旧 Release 可能
没有该文件；fetch 步骤同样容忍 404）。任一版本验包失败返回非零
退出码。只用标准库 + 控制仓库代码，无额外依赖。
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
    """用 gh api 取 Release assets 列表写入 dest；失败返回 False。"""
    try:
        proc = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases/{release_id}/assets"],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"::warning::gh api 调用失败（{e}），本次不做附件身份核对")
        return False
    if proc.returncode != 0:
        print(f"::warning::gh api 取附件列表失败 "
              f"（repos/{repo}/releases/{release_id}/assets），"
              f"本次不做附件身份核对")
        return False
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        print("::warning::gh api 返回的附件列表不是合法 JSON，"
              "本次不做附件身份核对")
        return False
    if not isinstance(data, list):
        print("::warning::gh api 返回的附件列表不是数组，"
              "本次不做附件身份核对")
        return False
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return True


def version_fingerprint(version):
    """版本的制品指纹：(version, [(file, sha256, size), ...])。"""
    assets = sorted(
        (a.get("file"), a.get("sha256"), a.get("size"))
        for a in version.get("assets") or [])
    return (str(version.get("version")), tuple(assets))


def load_base_registration(path, base_ref):
    """取 base_ref 中的登记文件内容；文件不存在或读失败返回 None。"""
    if not base_ref:
        return None
    try:
        proc = subprocess.run(
            ["git", "show", f"{base_ref}:{path}"],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        return yaml.safe_load(proc.stdout) or {}
    except yaml.YAMLError:
        return None


def verify_version(data, version, assets_root, control_dir, failures,
                   base_fingerprints, base_ref):
    if base_fingerprints is not None and \
            version_fingerprint(version) in base_fingerprints:
        print(f"SKIP {data.get('plugin_id')} {version.get('version')}："
              f"与 {base_ref} 相比未变化，跳过控制侧验包")
        return
    plugin_id = data.get("plugin_id")
    repo = data.get("repo")
    ver = str(version.get("version"))
    tag = version.get("tag") or f"v{ver}"
    vdir = os.path.join(assets_root, plugin_id, ver)
    ra_path = os.path.join(vdir, "release-assets.json")
    if not os.path.exists(ra_path):
        print(f"WARN {plugin_id} {ver}：无 release-assets.json，"
              f"跳过控制侧验包")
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
        cmd += ["--asset-identities", identities,
                "--require-asset-identities"]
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
    i = 1
    while i < len(argv):
        if argv[i] == "--assets-root":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>]", file=sys.stderr)
                return 2
            assets_root = argv[i + 1]
            i += 2
        elif argv[i] == "--control-dir":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>]", file=sys.stderr)
                return 2
            control_dir = argv[i + 1]
            i += 2
        elif argv[i] == "--base-ref":
            if i + 1 >= len(argv):
                print("用法：verify_control.py <登记文件.yaml>... "
                      "--assets-root <目录> --control-dir <目录> "
                      "[--base-ref <git 引用>]", file=sys.stderr)
                return 2
            base_ref = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if not args or not assets_root or not control_dir:
        print("用法：verify_control.py <登记文件.yaml>... "
              "--assets-root <目录> --control-dir <目录> "
              "[--base-ref <git 引用>]", file=sys.stderr)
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
        if base_data is None:
            base_fingerprints = None  # 无基线：全部版本都验
        else:
            base_fingerprints = {
                version_fingerprint(v)
                for v in base_data.get("versions") or []}
        for v in data.get("versions") or []:
            verify_version(data, v, assets_root, control_dir, failures,
                           base_fingerprints, base_ref)
    if failures:
        print(f"控制侧验包失败（{len(failures)} 项）：", file=sys.stderr)
        for msg in failures:
            print(f"  FAIL: {msg}", file=sys.stderr)
        return 1
    print("控制侧验包完成：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
