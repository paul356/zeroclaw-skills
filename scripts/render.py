#!/usr/bin/env python3
"""render.py —— 把 template/ + pack.env 渲染成一个可运行的 ZeroClaw home。

设计要点：
  * 全部路径都按"包解压到哪就指向哪"重算，所以解压到任何目录都能直接跑；
  * 不复制 skills，只在 workspace 里建一个相对符号链接，指向包根的 skills/；
  * 幂等：config.toml 已存在就跳过（除非 --force），workspace 里缺的文件才补，不覆盖用户改动。
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import sys
from pathlib import Path

TOML_TRUE = {"1", "true", "yes", "on", "y"}


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        env[k.strip()] = v
    return env


def find_cua() -> str:
    cand = []
    home = Path(os.path.expanduser("~"))
    tools = home / ".hermes" / "tools"
    if tools.is_dir():
        cand += sorted(tools.glob("cua-driver-*/cua-driver"), reverse=True)
    cand += [home / ".local/bin/cua-driver", Path("/usr/local/bin/cua-driver")]
    for c in cand:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    found = shutil.which("cua-driver")
    return found or ""


def render(pack: Path, force: bool, resync: bool = False) -> int:
    home = pack / "home"
    env_file = pack / "pack.env"
    env = {**load_env(pack / "pack.env.example"), **load_env(env_file), **os.environ}

    def get(key: str, default: str = "") -> str:
        return (env.get(key) or default).strip()

    agent = get("AGENT_NAME", "0claw001") or "0claw001"
    provider = get("PROVIDER", "qwen") or "qwen"
    api_key = get("API_KEY")
    lark_id = get("LARK_APP_ID")
    lark_secret = get("LARK_APP_SECRET")
    peer_id = get("PEER_ID")
    cua_bin = get("CUA_BIN") or find_cua()

    values = {
        "PACK": str(pack),
        "HOME": str(home),
        "AGENT": agent,
        "PROVIDER": provider,
        "PY": sys.executable or "/usr/bin/python3",
        "API_KEY": api_key,
        "MODEL_URI": get("MODEL_URI", "https://api.openai.com/v1"),
        "MODEL_NAME": get("MODEL_NAME", "gpt-4o-mini"),
        "LARK_APP_ID": lark_id,
        "LARK_APP_SECRET": lark_secret,
        "LARK_USE_FEISHU": "true" if get("LARK_USE_FEISHU", "true").lower() in TOML_TRUE else "false",
        "PEER_ID": peer_id,
        "GATEWAY_PORT": get("GATEWAY_PORT", "42617"),
        "PEER_GROUP": get("PEER_GROUP", f"lark_{agent}"),
        "CHANNEL_KEY": get("CHANNEL_KEY", f"lark.{agent}"),
        "CUA_BIN": cua_bin,
        "CUA_DISPLAY": get("CUA_DISPLAY", ":0"),
        "CUA_XAUTHORITY": get("CUA_XAUTHORITY", str(Path(os.path.expanduser("~")) / ".Xauthority")),
    }

    # agent 挂的 channel / bundle
    channels: list[str] = []
    bundles = ["bridge"]
    if lark_id and lark_secret:
        channels.append(f"lark.{agent}")
    if cua_bin:
        bundles.insert(0, "desktop")
    values["CHANNELS"] = "[" + ", ".join(f'"{c}"' for c in channels) + "]"
    values["BUNDLES"] = "[" + ", ".join(f'"{b}"' for b in bundles) + "]"

    def sub(text: str) -> str:
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", v)
        return text

    out: list[str] = []
    cond = lambda name: bool(values.get(name, "").strip())  # noqa: E731
    for line in (pack / "template" / "config.toml.tmpl").read_text(encoding="utf-8").splitlines():
        if line.startswith("#@include"):
            parts = line.split()
            frag = parts[1]
            keep = True
            if "if" in parts:
                keep = cond(parts[parts.index("if") + 1])
            if keep:
                frag_path = pack / "template" / frag
                out.append(sub(frag_path.read_text(encoding="utf-8").rstrip("\n")))
            continue
        out.append(sub(line))

    home.mkdir(parents=True, exist_ok=True)
    (home / "state").mkdir(exist_ok=True)
    (home / "data").mkdir(exist_ok=True)

    cfg = home / "config.toml"
    if cfg.exists() and not force:
        old = ""
        first = cfg.read_text(encoding="utf-8").splitlines()[:1]
        if first and first[0].startswith("# pack: "):
            old = first[0][len("# pack: "):].strip()
        if old and old != str(pack):
            body = cfg.read_text(encoding="utf-8").replace(old, str(pack))
            cfg.write_text(body, encoding="utf-8")
            print(f"ok    包路径从 {old} 换到 {pack}，配置已就地更新（手工改动保留）")
        else:
            print(f"skip  config.toml 已存在（要重写加 --force）：{cfg}")
    else:
        tmp = cfg.with_suffix(".tmp")
        text = f"# pack: {pack}\n" + "\n".join(out)
        text = re.sub(r"\n{3,}", "\n\n", text)
        tmp.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        tmp.replace(cfg)
        print(f"ok    生成 {cfg}")

    # workspace：缺的文件才补，不覆盖用户改动
    ws = home / "agents" / agent / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    for src in sorted((home / "agent-template").iterdir()):
        if src.is_file() and not (ws / src.name).exists():
            shutil.copy2(src, ws / src.name)
            print(f"ok    补齐 workspace/{src.name}")

    # skills：零拷贝。skill 随包就躺在 home/shared/skills/main/，
    # 模板里用 [skill_bundles.main] directory = "shared/skills/main" 注册（相对路径），
    # 所以运行期不复制、不同步，包挪位置也不用改。
    # 注意：bundle 只有被 agents.<alias>.skill_bundles 列出才生效，后加的 agent 不会自动继承。
    # 想要"所有 agent 都自动有"，用 skills.open_skills_dir（绝对路径 + <dir>/skills/<name>/SKILL.md），
    # 那是 install-existing.sh 的默认做法；独立模式因为整包会搬家，留着相对路径的 bundle。
    bundle_dir = home / "shared" / "skills" / "main"
    if not bundle_dir.is_dir():
        print(f"XX 包里缺 skill 目录：{bundle_dir}", file=sys.stderr)
        return 1
    n_skills = sum(1 for d in bundle_dir.iterdir() if (d / "SKILL.md").is_file())
    if n_skills == 0:
        print(f"XX {bundle_dir} 下没有 SKILL.md", file=sys.stderr)
        return 1

    # bridge.env：不随包发行（里面是本机代理/路径），首次运行按包位置生成
    benv = home / "mcp" / "bridge" / "bridge.env"
    example = benv.with_name("bridge.env.example")
    want = {
        "BRIDGE_WORKDIR": str(ws),
        "BRIDGE_PROXY": get("BRIDGE_PROXY"),
        "BRIDGE_FIRECRAWL_URL": get("BRIDGE_FIRECRAWL_URL", "http://localhost:3002"),
    }
    want = {k: v for k, v in want.items() if v}
    if not benv.exists():
        base = example.read_text(encoding="utf-8") if example.exists() else ""
        base += "\n# --- 由 start.sh 按本包位置自动生成 ---\n"
        base += "".join(f"{k}={v}\n" for k, v in want.items())
        benv.write_text(base, encoding="utf-8")
        print("ok    bridge.env 已生成（workdir 指向本包）")
    else:
        lines = benv.read_text(encoding="utf-8").splitlines()
        out2, seen = [], set()
        for ln in lines:
            k = ln.split("=", 1)[0].strip() if "=" in ln and not ln.lstrip().startswith("#") else None
            if k in want:
                out2.append(f"{k}={want[k]}"); seen.add(k)
            else:
                out2.append(ln)
        for k, v in want.items():
            if k not in seen:
                out2.append(f"{k}={v}")
        benv.write_text("\n".join(out2).rstrip("\n") + "\n", encoding="utf-8")
        print("ok    bridge.env 已对齐本包路径")
    os.chmod(benv, stat.S_IRUSR | stat.S_IWUSR)

    missing = [k for k in ("API_KEY",) if not values.get(k)]
    if lark_id and not lark_secret:
        missing.append("LARK_APP_SECRET")
    if missing:
        print()
        print("缺配置：" + ", ".join(missing) + f"  —— 写进 {env_file} 再重跑（不需要 --force）")
        print("      模型不可用不会阻止启动，但 agent 不能思考。")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    proj = Path(__file__).resolve().parent.parent
    if "--pack" in args:
        proj = Path(args[args.index("--pack") + 1]).resolve()
    sys.exit(render(proj, force="--force" in args, resync="--resync-skills" in args))