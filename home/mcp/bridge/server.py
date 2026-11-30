#!/usr/bin/env python3
"""bridge — a stdlib-only MCP server for the tools ZeroClaw does not ship.

Design goals (deliberate, do not "improve" without a reason):

1. **Zero install weight.** Python 3.9+ stdlib only. No venv, no pip, no build
   step. `python3 server.py` is the whole install.
2. **Self-contained.** Nothing here reads `~/.hermes`. Optional settings live in
   `bridge.env` next to this file (env vars win over the file).
3. **Small surface.** Four tools, each one a capability ZeroClaw lacks:
   `web_search`, `web_extract`, `execute_code`, `process`.

MCP transport: newline-delimited JSON-RPC 2.0 on stdin/stdout. stdout carries
protocol frames only — all logging goes to stderr.
"""

from __future__ import annotations

import gzip
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser

SERVER_NAME = "bridge"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(HERE, "bridge.env")
DEFAULT_WORKDIR = os.path.expanduser("~")
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_TOOL_TEXT = 40_000          # chars returned to the model per tool call
MAX_EXEC_TIMEOUT = 300
PROC_BUFFER_CHARS = 200_000


# --------------------------------------------------------------------------
# settings
# --------------------------------------------------------------------------
def log(msg: str) -> None:
    sys.stderr.write(f"[bridge] {msg}\n")
    sys.stderr.flush()


def load_env_file(path: str = ENV_FILE) -> None:
    """Minimal KEY=VALUE loader. Real environment wins over the file."""
    if not os.path.isfile(path):
        _apply_proxy()
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if not key or key in os.environ:
                    continue
                os.environ[key] = os.path.expanduser(os.path.expandvars(val))
    except OSError as exc:  # pragma: no cover - config file is optional
        log(f"could not read {path}: {exc}")
    _apply_proxy()


def _apply_proxy() -> None:
    """BRIDGE_PROXY -> http(s)_proxy so urllib picks it up for every request.

    Python's urlopen caches its opener on first use, so this must run before
    the first network call.
    """
    proxy = setting("BRIDGE_PROXY")
    if not proxy:
        return
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        os.environ.setdefault(key, proxy)
    os.environ.setdefault("no_proxy", "localhost,127.0.0.1,::1")
    os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1,::1")


def setting(name: str, default: str = "") -> str:
    return os.environ.get(name, default) or default


def workdir(arg: str | None = None) -> str:
    if arg:
        return os.path.expanduser(arg)
    return os.path.expanduser(setting("BRIDGE_WORKDIR", DEFAULT_WORKDIR))


# --------------------------------------------------------------------------
# HTTP helpers (stdlib, gzip-aware, proxy-aware)
# --------------------------------------------------------------------------
def _decode_body(raw: bytes, headers) -> str:
    encoding = (headers.get("Content-Encoding") or "").lower()
    try:
        if "gzip" in encoding:
            raw = gzip.decompress(raw)
        elif "deflate" in encoding:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except (OSError, zlib.error):
        pass  # some servers mislabel; fall back to raw bytes

    charset = ""
    match = re.search(r"charset=([\w\-]+)", headers.get("Content-Type") or "", re.I)
    if match:
        charset = match.group(1)
    for candidate in filter(None, [charset, "utf-8", "gb18030"]):
        try:
            return raw.decode(candidate, errors="replace") if candidate != "utf-8" else raw.decode("utf-8")
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _is_local(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local")


def _decode_fallback(raw: bytes) -> str:
    for candidate in ("utf-8", "gb18030"):
        try:
            return raw.decode(candidate)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _curl_fetch(url: str, data: bytes | None, headers: dict | None, timeout: float) -> tuple[int, str]:
    """curl carries the request when available.

    Rationale: some search endpoints (DuckDuckGo among them) reject urllib's
    TLS/HTTP fingerprint with a 202 challenge even through a clean proxy, while
    the same request from curl succeeds. curl is everywhere, needs no Python
    package, and brings redirects, compression and proxy handling with it.
    """
    cmd = [
        "curl", "-sS", "--compressed", "-L",
        "--max-time", f"{max(timeout, 1):.0f}",
        "-A", UA,
        "-H", "Accept-Language: en-US,en;q=0.9,zh-CN;q=0.8",
        "-w", "\n%{http_code}",
    ]
    proxy = setting("BRIDGE_PROXY")
    if proxy and not _is_local(url):
        cmd += ["-x", proxy]
    for key, value in (headers or {}).items():
        cmd += ["-H", f"{key}: {value}"]
    payload = b""
    if data is not None:
        cmd += ["--data-binary", "@-"]
        payload = data
    cmd.append(url)

    try:
        done = subprocess.run(cmd, input=payload, capture_output=True, timeout=timeout + 15)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"timeout after {timeout:.0f}s") from exc
    except FileNotFoundError as exc:
        raise RuntimeError("curl not found") from exc

    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()[:200]
        raise RuntimeError(f"curl exit {done.returncode}: {detail}")

    body, _, status = done.stdout.rpartition(b"\n")
    try:
        code = int(status.strip())
    except ValueError:
        code = 0
    return code, _decode_fallback(body[:MAX_BODY_BYTES])


def fetch(
    url: str,
    data: bytes | None = None,
    headers: dict | None = None,
    timeout: float = 30.0,
) -> tuple[int, str]:
    backend = setting("BRIDGE_HTTP", "auto").lower()
    if backend in ("auto", "curl") and (backend == "curl" or shutil.which("curl")):
        return _curl_fetch(url, data, headers, timeout)

    hdrs = {
        "User-Agent": UA,
        "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, _decode_body(resp.read(MAX_BODY_BYTES), resp.headers)
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read(MAX_BODY_BYTES)
        except Exception:  # pragma: no cover
            pass
        return exc.code, _decode_body(body, exc.headers)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"network error: {exc.reason}") from exc


# --------------------------------------------------------------------------
# HTML -> text
# --------------------------------------------------------------------------
_SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "template"}
_BLOCK_TAGS = {
    "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "header", "footer", "pre", "blockquote", "ul", "ol",
    "table", "td", "th", "dd", "dt",
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:  # pragma: no cover - parser is lenient, but be safe
        return re.sub(r"<[^>]+>", " ", markup)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\f\v\u00a0]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def page_title(markup: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", markup, re.I | re.S)
    return html_mod.unescape(match.group(1)).strip() if match else ""


# --------------------------------------------------------------------------
# web_search
# --------------------------------------------------------------------------
def _firecrawl_base() -> str:
    return setting("BRIDGE_FIRECRAWL_URL", "http://localhost:3002").rstrip("/")


def _search_firecrawl(query: str, limit: int) -> list[dict]:
    """Self-hosted Firecrawl (or the cloud one) as the preferred backend.

    It is local, needs no API key, and returns clean {url,title,description}
    rows, which is why it runs before any HTML scraping.
    """
    if not setting("BRIDGE_FIRECRAWL_URL", "http://localhost:3002"):
        raise RuntimeError("BRIDGE_FIRECRAWL_URL disabled")
    payload = json.dumps({"query": query, "limit": limit}).encode()
    status, body = fetch(
        f"{_firecrawl_base()}/v2/search",
        data=payload,
        headers={"Content-Type": "application/json"},
        timeout=45,
    )
    if status >= 400:
        raise RuntimeError(f"firecrawl HTTP {status}: {body[:160]}")
    data = json.loads(body)
    rows = (data.get("data") or {}).get("web") or []
    return [
        {
            "title": row.get("title") or "",
            "url": row.get("url") or "",
            "snippet": row.get("description") or "",
        }
        for row in rows
    ][:limit]


def _scrape_firecrawl(url: str, max_chars: int, timeout: float) -> str:
    payload = json.dumps({"url": url, "formats": ["markdown"]}).encode()
    status, body = fetch(
        f"{_firecrawl_base()}/v2/scrape",
        data=payload,
        headers={"Content-Type": "application/json"},
        timeout=max(timeout, 30),
    )
    if status >= 400:
        raise RuntimeError(f"firecrawl HTTP {status}: {body[:160]}")
    data = json.loads(body).get("data") or {}
    return (data.get("markdown") or "")[:max_chars]


class _DDGParser(HTMLParser):
    """Collects result__a (title/link) and result__snippet (body) rows."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self._mode: str | None = None
        self._href = ""
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self._flush()
            self._mode = "title"
            self._href = attr.get("href") or ""
            self._buf = []
        elif "result__snippet" in classes and self._mode is None:
            self._mode = "snippet"
            self._buf = []

    def handle_endtag(self, tag):
        if tag in ("a", "div", "span") and self._mode:
            self._flush()

    def handle_data(self, data):
        if self._mode:
            self._buf.append(data)

    def _flush(self):
        text = html_mod.unescape(" ".join("".join(self._buf).split()))
        if self._mode == "title" and text:
            self.rows.append({"title": text, "url": _unwrap_ddg(self._href), "snippet": ""})
        elif self._mode == "snippet" and text and self.rows and not self.rows[-1]["snippet"]:
            self.rows[-1]["snippet"] = text
        self._mode = None
        self._href = ""
        self._buf = []


def _unwrap_ddg(href: str) -> str:
    if "uddg=" not in href:
        return href
    parsed = urllib.parse.urlparse(href if href.startswith("http") else "https:" + href)
    target = urllib.parse.parse_qs(parsed.query).get("uddg")
    return target[0] if target else href


def _search_ddg(query: str, limit: int) -> list[dict]:
    payload = urllib.parse.urlencode({"q": query, "kl": ""}).encode()
    status, body = fetch(
        "https://html.duckduckgo.com/html/",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": "https://html.duckduckgo.com/"},
        timeout=25,
    )
    if status == 202 or "result__a" not in body:
        raise RuntimeError(
            f"duckduckgo returned no results (HTTP {status}). "
            "It gates datacenter IPs: set BRIDGE_PROXY in bridge.env, "
            "or configure TAVILY_API_KEY / BRAVE_API_KEY."
        )
    parser = _DDGParser()
    parser.feed(body)
    return parser.rows[:limit]


def _search_tavily(query: str, limit: int) -> list[dict]:
    key = setting("TAVILY_API_KEY")
    if not key:
        raise RuntimeError("TAVILY_API_KEY not set")
    payload = json.dumps({"api_key": key, "query": query, "max_results": limit}).encode()
    status, body = fetch(
        "https://api.tavily.com/search",
        data=payload,
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    data = json.loads(body)
    if status >= 400:
        raise RuntimeError(f"tavily HTTP {status}: {str(data)[:200]}")
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
        for r in data.get("results", [])
    ][:limit]


def _search_brave(query: str, limit: int) -> list[dict]:
    key = setting("BRAVE_API_KEY")
    if not key:
        raise RuntimeError("BRAVE_API_KEY not set")
    url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(
        {"q": query, "count": limit}
    )
    status, body = fetch(url, headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=30)
    if status >= 400:
        raise RuntimeError(f"brave HTTP {status}: {body[:200]}")
    results = json.loads(body).get("web", {}).get("results", [])
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
        for r in results
    ][:limit]


def tool_web_search(args: dict) -> dict:
    query = (args.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    limit = max(1, min(int(args.get("max_results") or 5), 10))
    order = ["firecrawl", "ddg", "tavily", "brave"]
    configured = setting("BRIDGE_SEARCH_BACKEND", "auto").lower()
    if configured != "auto":
        order = [b for b in configured.split(",") if b] or order

    errors = []
    for backend in order:
        try:
            results = {
                "firecrawl": _search_firecrawl,
                "ddg": _search_ddg,
                "tavily": _search_tavily,
                "brave": _search_brave,
            }[backend](query, limit)
            if results:
                return {"backend": backend, "query": query, "results": results}
            errors.append(f"{backend}: 0 results")
        except (RuntimeError, ValueError, KeyError) as exc:
            errors.append(f"{backend}: {exc}")
    return {"query": query, "results": [], "errors": errors}


# --------------------------------------------------------------------------
# web_extract
# --------------------------------------------------------------------------
def tool_web_extract(args: dict) -> dict:
    urls = args.get("urls") or ([args["url"]] if args.get("url") else [])
    if not urls:
        raise ValueError("url or urls is required")
    max_chars = max(500, min(int(args.get("max_chars") or 8000), MAX_TOOL_TEXT))
    docs = []
    for url in urls[:5]:
        entry = {"url": url}
        try:
            status, body = fetch(url, timeout=float(args.get("timeout") or 30))
            entry["status"] = status
            if args.get("raw"):
                entry["text"] = body[:max_chars]
                entry["extractor"] = "raw"
            else:
                entry["title"] = page_title(body)
                text = html_to_text(body)
                entry["extractor"] = "html"
                # JS-rendered pages come back nearly empty from plain HTTP;
                # let the local Firecrawl render them before giving up.
                if len(text) < 400 and not args.get("no_render"):
                    try:
                        rendered = _scrape_firecrawl(url, max_chars, float(args.get("timeout") or 30))
                        if len(rendered) > len(text):
                            text, entry["extractor"] = rendered, "firecrawl"
                    except (RuntimeError, ValueError):
                        pass
                entry["text"] = text[:max_chars]
        except (RuntimeError, ValueError) as exc:
            entry["error"] = str(exc)
        docs.append(entry)
    return {"documents": docs}


# --------------------------------------------------------------------------
# execute_code
# --------------------------------------------------------------------------
def _truncate(text: str, limit: int = MAX_TOOL_TEXT) -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    return f"{text[:head]}\n… [{len(text) - limit} chars truncated] …\n{text[-tail:]}"


def tool_execute_code(args: dict) -> dict:
    code = args.get("code") or ""
    if not code.strip():
        raise ValueError("code is required")
    lang = (args.get("language") or "python").lower()
    if lang in ("python", "python3", "py"):
        cmd = [sys.executable or "python3", "-c", code]
    elif lang in ("bash", "sh", "shell"):
        cmd = ["bash", "-lc", code]
    else:
        raise ValueError(f"unsupported language: {lang}")

    timeout = max(1.0, min(float(args.get("timeout") or 30), MAX_EXEC_TIMEOUT))
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    started = time.time()
    try:
        done = subprocess.run(
            cmd, cwd=workdir(args.get("cwd")), capture_output=True, text=True, timeout=timeout, env=env
        )
        out, err, code_ = done.stdout, done.stderr, done.returncode
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        def _as_text(value):
            return value.decode("utf-8", "replace") if isinstance(value, bytes) else (value or "")

        out, err, code_, timed_out = _as_text(exc.stdout), _as_text(exc.stderr), None, True
    except FileNotFoundError as exc:
        raise RuntimeError(f"interpreter not found: {exc}") from exc

    return {
        "language": lang,
        "exit_code": code_,
        "timed_out": timed_out,
        "duration_ms": int((time.time() - started) * 1000),
        "stdout": _truncate(out),
        "stderr": _truncate(err),
    }


# --------------------------------------------------------------------------
# process — background jobs that outlive one tool call
# --------------------------------------------------------------------------
class _Proc:
    def __init__(self, proc_id: str, command: str, cwd: str) -> None:
        self.id = proc_id
        self.command = command
        self.cwd = cwd
        self.started = time.time()
        self.proc = subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=dict(os.environ, PYTHONUNBUFFERED="1"),
        )
        self.buffer = ""
        self.lock = threading.Lock()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for chunk in self.proc.stdout:
            with self.lock:
                self.buffer += chunk
                if len(self.buffer) > PROC_BUFFER_CHARS:
                    self.buffer = self.buffer[-PROC_BUFFER_CHARS:]
        self.proc.wait()

    def state(self) -> str:
        return "running" if self.proc.poll() is None else "exited"

    def tail(self, max_chars: int) -> str:
        with self.lock:
            return self.buffer[-max_chars:]

    def as_dict(self, max_chars: int | None = None) -> dict:
        info = {
            "id": self.id,
            "command": self.command,
            "cwd": self.cwd,
            "state": self.state(),
            "exit_code": self.proc.poll(),
            "uptime_s": int(time.time() - self.started),
        }
        if max_chars:
            info["output"] = self.tail(max_chars)
        return info


_PROCS: dict[str, _Proc] = {}
_PROCS_LOCK = threading.Lock()
_PROC_SEQ = 0


def _get_proc(proc_id: str) -> _Proc:
    proc = _PROCS.get(proc_id)
    if proc is None:
        known = ", ".join(sorted(_PROCS)) or "none"
        raise ValueError(f"unknown process id {proc_id} (known: {known})")
    return proc


def tool_process(args: dict) -> dict:
    global _PROC_SEQ
    action = (args.get("action") or "list").lower()

    if action == "spawn":
        command = (args.get("command") or "").strip()
        if not command:
            raise ValueError("command is required")
        cwd = workdir(args.get("cwd"))
        with _PROCS_LOCK:
            _PROC_SEQ += 1
            proc_id = args.get("id") or f"p{_PROC_SEQ}"
            if proc_id in _PROCS and _PROCS[proc_id].state() == "running":
                raise ValueError(f"process {proc_id} already running")
            _PROCS[proc_id] = _Proc(proc_id, command, cwd)
        time.sleep(0.15)
        return _PROCS[proc_id].as_dict(max_chars=4000)

    if action == "list":
        with _PROCS_LOCK:
            return {"processes": [p.as_dict() for p in _PROCS.values()]}

    if action in ("poll", "log", "status"):
        proc = _get_proc(args.get("id") or "")
        raw = proc.tail(MAX_TOOL_TEXT)
        if args.get("tail_lines"):
            raw = "\n".join(raw.splitlines()[-int(args["tail_lines"]):])
        return proc.as_dict(max_chars=None) | {"output": raw}

    if action == "write":
        proc = _get_proc(args.get("id") or "")
        data = args.get("data") or ""
        if proc.proc.stdin is None or proc.state() != "running":
            raise ValueError(f"process {proc.id} is not accepting input")
        proc.proc.stdin.write(data)
        proc.proc.stdin.flush()
        return {"id": proc.id, "written": len(data)}

    if action == "kill":
        proc = _get_proc(args.get("id") or "")
        if proc.state() == "running":
            proc.proc.terminate()
            try:
                proc.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.proc.kill()
        return proc.as_dict()

    # forget finished processes so the table does not grow forever
    if action == "clean":
        with _PROCS_LOCK:
            dead = [pid for pid, p in _PROCS.items() if p.state() != "running"]
            for pid in dead:
                del _PROCS[pid]
        return {"removed": dead}

    raise ValueError(f"unknown action: {action}")


# --------------------------------------------------------------------------
# tool registry
# --------------------------------------------------------------------------
TOOLS = [
    {
        "name": "web_search",
        "description": (
            "Search the web and return titles, URLs and snippets. Backends tried in "
            "order: local Firecrawl (BRIDGE_FIRECRAWL_URL), DuckDuckGo HTML, then "
            "Tavily / Brave when their API keys are set. Use before web_extract."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            "required": ["query"],
        },
        "handler": tool_web_search,
    },
    {
        "name": "web_extract",
        "description": (
            "Fetch one or more URLs and return readable text (HTML stripped) plus the "
            "page title. Falls back to the local Firecrawl renderer for JS-heavy pages. "
            "Set raw=true to get the response body verbatim."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Single URL."},
                "urls": {"type": "array", "items": {"type": "string"}, "description": "Up to 5 URLs."},
                "max_chars": {"type": "integer", "default": 8000, "maximum": MAX_TOOL_TEXT},
                "raw": {"type": "boolean", "default": False},
                "timeout": {"type": "number", "default": 30},
            },
        },
        "handler": tool_web_extract,
    },
    {
        "name": "execute_code",
        "description": (
            "Run a short python or bash program in a fresh subprocess and return "
            "exit code, stdout and stderr. Use for computation, file transforms and "
            "one-shot scripts; use `process` for anything long-running."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "language": {"type": "string", "enum": ["python", "bash"], "default": "python"},
                "timeout": {"type": "number", "default": 30, "maximum": MAX_EXEC_TIMEOUT},
                "cwd": {"type": "string", "description": "Working directory (defaults to BRIDGE_WORKDIR)."},
            },
            "required": ["code"],
        },
        "handler": tool_execute_code,
    },
    {
        "name": "process",
        "description": (
            "Manage background shell processes that outlive a single call. "
            "action=spawn{command} -> id; poll{id} returns status + output tail; "
            "write{id,data} sends stdin; kill{id} stops it; list shows all; clean reaps exited ones."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["spawn", "poll", "log", "write", "kill", "list", "clean"],
                    "default": "list",
                },
                "command": {"type": "string", "description": "Shell command (action=spawn)."},
                "id": {"type": "string", "description": "Process id."},
                "data": {"type": "string", "description": "Text written to stdin (action=write)."},
                "cwd": {"type": "string"},
                "tail_lines": {"type": "integer", "description": "Only return the last N lines."},
            },
            "required": ["action"],
        },
        "handler": tool_process,
    },
]
TOOL_MAP = {tool["name"]: tool for tool in TOOLS}


def _text_result(text: str, is_error: bool = False) -> dict:
    result = {"content": [{"type": "text", "text": _truncate(text)}]}
    if is_error:
        result["isError"] = True
    return result


def call_tool(name: str, args: dict) -> dict:
    tool = TOOL_MAP.get(name)
    if tool is None:
        return _text_result(f"unknown tool: {name}", is_error=True)
    try:
        result = tool["handler"](args or {})
        return _text_result(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        return _text_result(f"{type(exc).__name__}: {exc}", is_error=True)


# --------------------------------------------------------------------------
# JSON-RPC / MCP loop
# --------------------------------------------------------------------------
def _write(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _error(msg_id, code: int, message: str) -> None:
    _write({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def handle(request: dict) -> None:
    method = request.get("method")
    msg_id = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        requested = params.get("protocolVersion")
        _write({
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": requested if isinstance(requested, str) else PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        })
    elif method in ("notifications/initialized", "initialized"):
        return  # notification: no response
    elif method == "ping":
        _write({"jsonrpc": "2.0", "id": msg_id, "result": {}})
    elif method == "tools/list":
        _write({
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "tools": [
                    {"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                    for t in TOOLS
                ]
            },
        })
    elif method == "tools/call":
        name = params.get("name") or ""
        _write({"jsonrpc": "2.0", "id": msg_id, "result": call_tool(name, params.get("arguments") or {})})
    else:
        if msg_id is not None:
            _error(msg_id, -32601, f"method not found: {method}")


def serve() -> int:
    load_env_file()
    log(f"{SERVER_NAME} {SERVER_VERSION} ready (workdir={workdir()}, python={sys.version.split()[0]})")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            _error(None, -32700, f"parse error: {exc}")
            continue
        if not isinstance(request, dict):
            _error(None, -32600, "invalid request")
            continue
        try:
            handle(request)
        except Exception as exc:  # pragma: no cover - keep the server alive
            log(f"handler failed: {exc!r}")
            if request.get("id") is not None:
                _error(request.get("id"), -32603, f"internal error: {exc}")
    return 0


# --------------------------------------------------------------------------
# selftest
# --------------------------------------------------------------------------
def selftest() -> int:
    load_env_file()
    checks = []

    def check(name, fn):
        started = time.time()
        try:
            detail = fn()
            checks.append({"check": name, "ok": True, "detail": detail,
                           "ms": int((time.time() - started) * 1000)})
        except Exception as exc:
            checks.append({"check": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}",
                           "ms": int((time.time() - started) * 1000)})

    check("execute_code", lambda: tool_execute_code({"code": "print(sum(range(10)))"})["stdout"].strip())
    check("process", lambda: (
        tool_process({"action": "spawn", "id": "selftest", "command": "echo hi && sleep 0.3"}),
        time.sleep(0.5),
        tool_process({"action": "poll", "id": "selftest"})["output"].strip(),
        tool_process({"action": "clean"}),
    )[2])
    check("web_extract", lambda: tool_web_extract({"url": "https://example.com", "max_chars": 200})["documents"][0].get("text", "")[:60])

    def _search_probe():
        out = tool_web_search({"query": "python json module", "max_results": 3})
        if not out.get("results"):
            raise RuntimeError("; ".join(out.get("errors") or ["no results"]))
        return f"{out['backend']}: {out['results'][0]['url'][:60]}"

    check("web_search", _search_probe)

    if not os.path.isfile(ENV_FILE):
        log(f"warning: {ENV_FILE} missing — copy bridge.env.example if search fails")

    print(json.dumps({"server": SERVER_NAME, "version": SERVER_VERSION, "checks": checks},
                     ensure_ascii=False, indent=2))
    return 0 if all(c["ok"] for c in checks) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    raise SystemExit(serve())