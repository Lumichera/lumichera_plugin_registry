#!/usr/bin/env python3
"""TUF 发布/续签辅助（供 sign-publish.yml 与 renew.yml 调用）。

工具选型（2026-12-02 定）：签名用 go-tuf 官方 CLI（旧模块 v0.7.0，cmd/tuf），
与离线根密钥仪式同一工具链；本脚本只做 CI 里 CLI 不负责的部分：

  fetch         从线上 Pages 把当前已发布元数据/目标拉回成本地 TUF 仓库布局
                （repository/ 版本化文件 + staged/ 无版本号副本）；线上还没有
                任何发布时，用 --bootstrap-root 指定的信任根（如 tuf/1.root.json）
                播种。另把历史 N.root.json 全部取回（静态站须保留全部历史根）。
  verify-assets 签名前复核：按登记逐个下载 Release 附件到临时目录，
                调 scripts/verify_release.py 核对大小与 SHA-256。
  flip-approved 把登记里全部版本的 approved 置 true（仅改工作区副本，
                供同一次运行的 build_catalog 使用；持久化由工作流另开 PR）。
  expiry        只读线上元数据，输出各角色 expires 与剩余天数（JSON）。
  assemble      commit 后把 repository/ 组装成 Pages 站点 dist/
                （metadata/ + 带摘要 targets/；panel.json 由调用方保留；
                icons/ 下另写无前缀别名，使 panel.json 的逻辑图标路径
                在一致性快照下也能命中）。
  verify        用 python-tuf ngclient 以信任根对线上站点做一次完整客户端
                更新并下载 catalog.json / revocations.json，独立验签探测。

仅标准库（verify 子命令额外需要 pip 包 `tuf`；verify-assets 需要 PyYAML）。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone

UA = {"User-Agent": "lumichera-registry-tuf-publish"}


def http_get(url):
    """返回 (status, bytes)；404 返回 (404, b'')。"""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except urllib.error.URLError as e:
        raise SystemExit(f"网络错误 {url}: {e}")


def meta_name(versioned, version, role):
    return f"{version}.{role}.json" if versioned else f"{role}.json"


def parse_meta(raw):
    return json.loads(raw.decode("utf-8"))["signed"]


def cmd_fetch(args):
    base = args.base_url.rstrip("/")
    repo = args.repo_dir
    for d in ("keys", "staged/targets", "repository/targets"):
        os.makedirs(os.path.join(repo, d), exist_ok=True)

    status, raw = http_get(f"{base}/metadata/timestamp.json")
    if status == 404:
        if not args.bootstrap_root:
            raise SystemExit("线上尚无发布且未提供 --bootstrap-root，无法播种")
        with open(args.bootstrap_root, "rb") as f:
            root_raw = f.read()
        root = parse_meta(root_raw)
        ver = root["version"]
        with open(os.path.join(repo, "repository", f"{ver}.root.json"), "wb") as f:
            f.write(root_raw)
        with open(os.path.join(repo, "staged", "root.json"), "wb") as f:
            f.write(root_raw)
        print(json.dumps({"mode": "bootstrap", "root_version": ver}))
        return 0

    ts = parse_meta(raw)
    save(repo, "timestamp.json", raw, staged_name="timestamp.json")

    snap_meta = ts["meta"]["snapshot.json"]
    snap_ver = snap_meta["version"]
    raw = get_verified(base, meta_name(True, snap_ver, "snapshot"), snap_meta)
    snap = parse_meta(raw)
    save(repo, f"{snap_ver}.snapshot.json", raw, staged_name="snapshot.json")

    tgt_meta = snap["meta"]["targets.json"]
    tgt_ver = tgt_meta["version"]
    raw = get_verified(base, meta_name(True, tgt_ver, "targets"), tgt_meta)
    tgt = parse_meta(raw)
    save(repo, f"{tgt_ver}.targets.json", raw, staged_name="targets.json")

    # go-tuf 生成的 snapshot meta 不含 root.json 条目（2026-12-02 线上实测），
    # 当前根版本靠逐个探测 N.root.json 直到 404 来确定，并取回全部历史根。
    root_ver = 0
    n = 1
    while True:
        status, raw_n = http_get(f"{base}/metadata/{n}.root.json")
        if status != 200:
            break
        root_ver = n
        with open(os.path.join(repo, "repository", f"{n}.root.json"), "wb") as f:
            f.write(raw_n)
        with open(os.path.join(repo, "staged", "root.json"), "wb") as f:
            f.write(raw_n)
        n += 1
    if root_ver == 0:
        raise SystemExit("线上取不到任何 N.root.json，拒绝继续")

    for path, info in (tgt.get("targets") or {}).items():
        hashes = info["hashes"]
        # go-tuf 只写 sha512（2026-12-02 线上实测）；有一致性快照文件名
        # 前缀用元数据里给出的摘要，优先 sha256、否则 sha512。
        algo = "sha256" if "sha256" in hashes else "sha512"
        digest = hashes[algo]
        directory, _, fname = path.rpartition("/")
        hashed = f"{digest}.{fname}"
        rel = f"{directory}/{hashed}" if directory else hashed
        status, data = http_get(f"{base}/targets/{rel}")
        if status != 200:
            raise SystemExit(f"目标 {rel} 取不到（HTTP {status}）")
        if hashlib.new(algo, data).hexdigest() != digest:
            raise SystemExit(f"目标 {rel} 摘要不符")
        dest = os.path.join(repo, "repository", "targets", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)

    print(json.dumps({
        "mode": "fetched", "root_version": root_ver,
        "targets_version": tgt_ver, "snapshot_version": snap_ver,
        "targets_expires": tgt["expires"], "snapshot_expires": snap["expires"],
        "timestamp_expires": ts["expires"],
    }))
    return 0


def get_verified(base, name, meta):
    status, raw = http_get(f"{base}/metadata/{name}")
    if status != 200:
        raise SystemExit(f"元数据 {name} 取不到（HTTP {status}）")
    digest = (meta.get("hashes") or {}).get("sha512")
    if digest and hashlib.sha512(raw).hexdigest() != digest:
        raise SystemExit(f"元数据 {name} sha512 不符")
    return raw


def save(repo, versioned_name, raw, staged_name):
    with open(os.path.join(repo, "repository", versioned_name), "wb") as f:
        f.write(raw)
    with open(os.path.join(repo, "staged", staged_name), "wb") as f:
        f.write(raw)


def cmd_verify_assets(args):
    import yaml  # PyYAML，工作流里安装
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    failures = 0
    for reg in sorted(os.listdir(args.registry_dir)):
        if not reg.endswith(".yaml") or reg.startswith("_"):
            continue
        reg_path = os.path.join(args.registry_dir, reg)
        with open(reg_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        repo = data.get("repo")
        with tempfile.TemporaryDirectory() as td:
            for v in data.get("versions") or []:
                tag = v.get("tag")
                for a in v.get("assets") or []:
                    url = a.get("download_url")
                    status, blob = http_get(url)
                    if status != 200:
                        print(f"下载失败 {url}（HTTP {status}）")
                        failures += 1
                        continue
                    with open(os.path.join(td, a["file"]), "wb") as f:
                        f.write(blob)
                ra_url = f"https://github.com/{repo}/releases/download/{tag}/release-assets.json"
                status, blob = http_get(ra_url)
                if status == 200:
                    with open(os.path.join(td, "release-assets.json"), "wb") as f:
                        f.write(blob)
            r = subprocess.run(
                [sys.executable, os.path.join("scripts", "verify_release.py"), reg_path, td],
                capture_output=True, text=True)
            print(r.stdout.strip() or r.stderr.strip())
            if r.returncode != 0:
                failures += 1
    if failures:
        print(f"verify-assets: {failures} 项失败，中止")
        return 1
    print("verify-assets: 全部登记附件复核通过")
    return 0


def cmd_flip_approved(args):
    # 用行级替换而不是 YAML 重写：保留登记文件里的注释与排版。
    import re
    pat = re.compile(r"^(\s*approved:\s*)false(\s*(#.*)?)$", re.M)
    changed = []
    for reg in sorted(os.listdir(args.registry_dir)):
        if not reg.endswith(".yaml") or reg.startswith("_"):
            continue
        path = os.path.join(args.registry_dir, reg)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        new, n = pat.subn(lambda m: f"{m.group(1)}true{m.group(2)}", text)
        if n:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            changed.append(path)
    print(json.dumps({"flipped_files": changed}))
    return 0


def fetch_chain(base):
    """只读线上链，返回 {role: signed} 或 None（尚无发布）。"""
    status, raw = http_get(f"{base}/metadata/timestamp.json")
    if status == 404:
        return None
    ts = parse_meta(raw)
    snap_ver = ts["meta"]["snapshot.json"]["version"]
    status, raw = http_get(f"{base}/metadata/{snap_ver}.snapshot.json")
    if status != 200:
        raise SystemExit("snapshot 取不到")
    snap = parse_meta(raw)
    tgt_ver = snap["meta"]["targets.json"]["version"]
    status, raw = http_get(f"{base}/metadata/{tgt_ver}.targets.json")
    if status != 200:
        raise SystemExit("targets 取不到")
    tgt = parse_meta(raw)
    # snapshot meta 不含 root.json 条目：逐个探测 N.root.json 定当前版本
    root_ver = 0
    while True:
        status, raw = http_get(f"{base}/metadata/{root_ver + 1}.root.json")
        if status != 200:
            break
        root_ver += 1
        root_raw = raw
    if root_ver == 0:
        raise SystemExit("root 取不到")
    root = parse_meta(root_raw)
    return {"timestamp": ts, "snapshot": snap, "targets": tgt, "root": root}


def days_left(expires):
    t = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    return (t - datetime.now(timezone.utc)).total_seconds() / 86400.0


def cmd_expiry(args):
    chain = fetch_chain(args.base_url.rstrip("/"))
    if chain is None:
        print(json.dumps({"published": False}))
        return 0
    out = {"published": True}
    for role in ("root", "targets", "snapshot", "timestamp"):
        out[role] = {
            "version": chain[role]["version"],
            "expires": chain[role]["expires"],
            "days_left": round(days_left(chain[role]["expires"]), 2),
        }
    print(json.dumps(out))
    return 0


def cmd_assemble(args):
    repo, dist = args.repo_dir, args.dist
    meta_out = os.path.join(dist, "metadata")
    tgt_out = os.path.join(dist, "targets")
    shutil.rmtree(meta_out, ignore_errors=True)
    shutil.rmtree(tgt_out, ignore_errors=True)
    os.makedirs(meta_out)
    os.makedirs(tgt_out)
    rep = os.path.join(repo, "repository")
    for name in sorted(os.listdir(rep)):
        if name.endswith(".json"):
            shutil.copy2(os.path.join(rep, name), os.path.join(meta_out, name))
    src_targets = os.path.join(rep, "targets")
    for root_dir, _dirs, files in os.walk(src_targets):
        for name in files:
            rel = os.path.relpath(os.path.join(root_dir, name), src_targets)
            dest = os.path.join(tgt_out, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(root_dir, name), dest)
    # panel.json 引用的是图标的逻辑路径 targets/icons/<name>，但一致性
    # 快照下 repository 里的图标文件名带摘要前缀（<sha512>.<name>），
    # 直接发布会让面板图标 404。故为 icons/ 下带摘要前缀的文件额外
    # 写一份无前缀别名（与带前缀文件字节完全相同，图标本身仍以带
    # 前缀的目标形式受 targets 元数据签名保护；别名只是静态站点的
    # 便利路径）。sign-publish 与 renew 都经 assemble，此修复两边生效。
    icons_out = os.path.join(tgt_out, "icons")
    if os.path.isdir(icons_out):
        for name in sorted(os.listdir(icons_out)):
            digest, dot, rest = name.partition(".")
            if dot and rest and len(digest) in (64, 128) and \
                    all(c in "0123456789abcdef" for c in digest):
                alias = os.path.join(icons_out, rest)
                if not os.path.exists(alias):
                    shutil.copy2(os.path.join(icons_out, name), alias)
    print(f"assemble: metadata 与 targets 已组装到 {dist}")
    return 0


def cmd_verify(args):
    from tuf.ngclient import Updater  # pip 包 tuf，工作流里安装
    with tempfile.TemporaryDirectory() as td:
        meta_dir = os.path.join(td, "metadata")
        tgt_dir = os.path.join(td, "targets")
        os.makedirs(meta_dir)
        os.makedirs(tgt_dir)
        # 信任根的传入方式随 python-tuf 版本不同：v7 用 bootstrap= 参数，
        # 更早版本用 metadata_dir/root.json 文件（个别版本用 trusted_root=）。
        # 两种都准备，按 Updater 签名自适应（2026-12-02 实测 v7.0.1）。
        import inspect
        with open(args.root, "rb") as f:
            trusted = f.read()
        with open(os.path.join(meta_dir, "root.json"), "wb") as f:
            f.write(trusted)
        kwargs = {}
        params = inspect.signature(Updater.__init__).parameters
        if "bootstrap" in params:
            kwargs["bootstrap"] = trusted
        elif "trusted_root" in params:
            kwargs["trusted_root"] = trusted
        updater = Updater(metadata_dir=meta_dir, metadata_base_url=args.base_url.rstrip("/") + "/metadata/",
                          target_dir=tgt_dir, target_base_url=args.base_url.rstrip("/") + "/targets/",
                          **kwargs)
        updater.refresh()
        for name in ("catalog.json", "revocations.json"):
            info = updater.get_targetinfo(name)
            if info is None:
                raise SystemExit(f"线上缺少目标 {name}")
            path = updater.find_cached_target(info) or updater.download_target(info)
            if not path or not os.path.exists(path):
                raise SystemExit(f"目标 {name} 下载失败")
            print(f"verify: {name} 验签与下载通过（{info.length} 字节）")
    print("verify: 线上验签探测通过")
    return 0


def main():
    p = argparse.ArgumentParser(description="TUF 发布/续签辅助")
    sub = p.add_subparsers(dest="cmd", required=True)

    q = sub.add_parser("fetch")
    q.add_argument("--base-url", required=True)
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--bootstrap-root")
    q.set_defaults(fn=cmd_fetch)

    q = sub.add_parser("verify-assets")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.set_defaults(fn=cmd_verify_assets)

    q = sub.add_parser("flip-approved")
    q.add_argument("--registry-dir", default="registry/plugins")
    q.set_defaults(fn=cmd_flip_approved)

    q = sub.add_parser("expiry")
    q.add_argument("--base-url", required=True)
    q.set_defaults(fn=cmd_expiry)

    q = sub.add_parser("assemble")
    q.add_argument("--repo-dir", required=True)
    q.add_argument("--dist", default="dist")
    q.set_defaults(fn=cmd_assemble)

    q = sub.add_parser("verify")
    q.add_argument("--base-url", required=True)
    q.add_argument("--root", required=True)
    q.set_defaults(fn=cmd_verify)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
