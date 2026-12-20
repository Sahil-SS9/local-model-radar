"""The real test engine for Model Radar testing (E10 P4).

- Downloads: the file (or split files) of the quant that fits, from Hugging Face, into its own folder under the
  downloads folder; resumable (.part + Range), streamed to disk, disk space checked first, stop honoured mid-file.
- Test server: the user's launch command (settings testing.launch, run without a shell; {model} and {port} filled in)
  is started for one test and stopped after it. The command decides where it runs (which GPU, or none), so that stays
  the user's choice. The radar never touches the serving server beyond reading whether it is busy.
- Idle: the machine's own serving server, read from /metrics (llama.cpp, vLLM) or /slots; a server that cannot say
  counts as busy, so testing waits rather than guess.
- Speed: the median of three runs, from the server's own timings. Quality: a fixed set graded strictly (5 items; the
  full set has 15).
Requests go only to the test server, the serving server and huggingface.co.
"""
import json
import math
import re
import shlex
import shutil
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from model_radar.hostenv import child_env
from model_radar.net import server_url_problem
from model_radar.testing import EngineError

HF = "https://huggingface.co"
BUSY_GAUGES = ("llamacpp:requests_processing", "llamacpp:requests_deferred", "vllm:num_requests_running",
               "vllm:num_requests_waiting")
SHARD = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)
SPEED_PROMPT = "Write one short paragraph about the sea."
CHUNK = 1 << 20


def _number(expected):
    return lambda text: text.strip().rstrip(".").replace(",", "") == expected


def _word(expected, case=False):
    return lambda text: (text.strip().strip(".!\"'") if case else text.strip().strip(".!\"'").lower()) == \
        (expected if case else expected.lower())


def _json(expected):
    def grade(text):
        body = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
        try:
            return json.loads(body) == expected
        except ValueError:
            return False
    return grade


QUALITY_SHORT = [
    ("arithmetic", "What is 17 multiplied by 23? Reply with only the number.", _number("391")),
    ("reverse", "Write the word 'model' backwards. Reply with only that word.", _word("ledom")),
    ("compare", "Which number is larger: 9.11 or 9.9? Reply with only the number.", _number("9.9")),
    ("json", 'Reply with only this JSON object and nothing else: {"ok": true}', _json({"ok": True})),
    ("instruction", "Reply with exactly the word READY in capital letters and nothing else.", _word("READY", case=True)),
]
QUALITY_FULL = QUALITY_SHORT + [
    ("capital", "What is the capital city of Australia? Reply with only the city name.", _word("Canberra")),
    ("letters", "How many times does the letter r appear in the word strawberry? Reply with only the number.",
     _number("3")),
    ("power", "What is 2 to the power of 10? Reply with only the number.", _number("1024")),
    ("leap", "How many days are in a leap year? Reply with only the number.", _number("366")),
    ("percent", "What is 15 percent of 200? Reply with only the number.", _number("30")),
    ("prime", "What is the smallest prime number greater than 13? Reply with only the number.", _number("17")),
    ("logic", "All bloops are razzies and all razzies are lazzies. Are all bloops lazzies? Reply with only yes or no.",
     _word("yes")),
    ("opposite", "What is the opposite of the word cold? Reply with only one word.", _word("hot")),
    ("french", "Translate the word hello into French. Reply with only the French word.", _word("bonjour")),
    ("sort", "Sort these numbers from smallest to largest: 3, 1, 2. Reply with only the numbers separated by commas "
             "and spaces.", lambda text: re.sub(r"\s+", " ", text.strip().rstrip(".")) == "1, 2, 3"),
]


def choose_files(api, variant, repo=None):
    """The repo's file (or split files, in order) for this quant: the variant must stand as its own token, so Q2_K is
    not Q2_K_S and Q4_K_M is not UD-Q4_K_M; vision projector files are skipped."""
    token = re.compile(rf"(?:^|[./-]){re.escape(variant)}(?=[.-])", re.IGNORECASE)
    ud = re.compile(rf"UD-{re.escape(variant)}(?=[.-])", re.IGNORECASE)
    found = []
    for s in (api or {}).get("siblings") or []:
        name = s.get("rfilename") or ""
        base = name.rsplit("/", 1)[-1]
        if not base.lower().endswith(".gguf") or "mmproj" in base.lower() or not token.search(base):
            continue
        if not variant.upper().startswith("UD-") and ud.search(base):
            continue
        size = s.get("size") or (s.get("lfs") or {}).get("size")
        if not size or int(size) <= 0:
            raise EngineError(f"{name} in {repo or 'this repo'} has no usable size on Hugging Face, so it was not "
                              "chosen (a model with an unknown size is never downloaded)")
        found.append((name, int(size)))
    if not found:
        raise EngineError(f"no {variant} file in this repo")
    groups = {SHARD.sub("", n.rsplit("/", 1)[-1]).lower() if SHARD.search(n) else n.lower() for n, _ in found}
    if len(groups) > 1:
        raise EngineError(f"several {variant} files in this repo: " + ", ".join(sorted(n for n, _ in found))[:200])
    return sorted(found)


def urllib_http(method, url, body=None, headers=None, timeout=30, sink=None):
    """The real transport: (status, body). A sink receives the body in chunks instead (downloads). Network errors
    come back as status 0, never as an exception. Only Hugging Face's redirects are followed (to its file store, with
    any key dropped on another host); a redirect from the test or serving server comes back as its status."""
    from model_radar.net import open_following, open_local
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": "model-radar/0.1 (testing)", **({"Content-Type": "application/json"} if data else {}),
            **(headers or {})}
    opener = open_following if urllib.parse.urlsplit(url).hostname == "huggingface.co" else open_local
    try:
        with opener(urllib.request.Request(url, data=data, method=method, headers=hdrs), timeout=timeout) as resp:
            if sink is None:
                return resp.status, resp.read(64 << 20)
            while chunk := resp.read(CHUNK):
                sink(chunk)
            return resp.status, b""
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read(4096)
        finally:
            exc.close()  # an error answer is an open response: release its connection now
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, str(exc).encode()


class _Stopped(Exception):
    pass


class LaunchEngine:
    def __init__(self, test_url, live_url, launch, downloads, test_key=None, live_key=None, hf_token=None,
                 http=urllib_http, popen=subprocess.Popen, sleep=time.sleep, free_bytes=None, load_timeout=900,
                 clock=time.monotonic):
        self.test_base = str(test_url).removesuffix("/models").removesuffix("/v1")
        self.live_base = str(live_url).removesuffix("/models").removesuffix("/v1") if live_url else None
        parts = urllib.parse.urlsplit(test_url)
        self.port = parts.port or (443 if parts.scheme == "https" else 80)  # {port} is never filled with "None"
        self.launch, self.downloads = launch, Path(downloads).expanduser()
        self.keys = {urllib.parse.urlsplit(self.test_base).netloc: test_key,
                     urllib.parse.urlsplit(self.live_base or "").netloc: live_key}
        self.hf_token, self.http, self.popen, self.sleep = hf_token, http, popen, sleep
        self.free_bytes, self.load_timeout, self.clock = free_bytes, load_timeout, clock
        self._proc = None

    # ---- requests: only to the test server, the serving server and huggingface.co ----

    def _http(self, method, url, body=None, headers=None, timeout=30, sink=None):
        parts = urllib.parse.urlsplit(url)
        local = {urllib.parse.urlsplit(self.test_base).netloc, urllib.parse.urlsplit(self.live_base or "").netloc}
        hdrs = dict(headers or {})
        if parts.netloc == "huggingface.co" and parts.scheme == "https":
            if self.hf_token:
                hdrs["Authorization"] = f"Bearer {self.hf_token}"
        elif parts.netloc in local - {""} and not server_url_problem(url):
            if self.keys.get(parts.netloc):
                hdrs["Authorization"] = f"Bearer {self.keys[parts.netloc]}"
        else:
            raise EngineError(f"not a server testing may call: {parts.netloc}")
        kwargs = {"body": body, "headers": hdrs, "timeout": timeout}
        if sink is not None:
            kwargs["sink"] = sink
        return self.http(method, url, **kwargs)

    # ---- idle: is the machine's serving server busy? ----

    def idle(self, machine):
        if not self.live_base:
            return False, f"cannot tell whether {machine} is busy: it has no serving server set, so testing waits"
        status, body = self._http("GET", self.live_base + "/metrics", timeout=5)
        if status == 200:
            busy, known = 0.0, False
            for line in body.decode("utf-8", "replace").splitlines():
                if line.startswith("#") or " " not in line:
                    continue
                name, _, value = line.rpartition(" ")
                if name.split("{")[0] in BUSY_GAUGES:
                    known = True
                    try:
                        reading = float(value)
                    except ValueError:
                        reading = math.nan
                    if not math.isfinite(reading) or reading < 0:  # can't tell counts as busy
                        return False, (f"cannot tell whether {machine} is busy: its server reported "
                                       f"{name.split('{')[0]} as {value[:20]!r}, so testing waits")
                    busy += reading
            if known:
                return (True, "") if busy == 0 else (False, f"{machine} is serving {busy:g} request(s)")
        status, body = self._http("GET", self.live_base + "/slots", timeout=5)
        if status == 200:
            try:
                slots = json.loads(body)
            except ValueError:
                slots = None
            if isinstance(slots, list):
                busy = sum(1 for s in slots if isinstance(s, dict) and s.get("is_processing"))
                return (True, "") if busy == 0 else (False, f"{machine} is serving {busy} request(s)")
        return False, (f"cannot tell whether {machine} is busy: its server shows neither /metrics nor /slots, "
                       "so testing waits")

    # ---- downloads ----

    def _folder(self, repo):
        return self.downloads / repo.replace("/", "__")

    def _free(self, folder):
        if self.free_bytes is None:
            return shutil.disk_usage(folder).free
        return self.free_bytes(folder) if callable(self.free_bytes) else self.free_bytes

    def download(self, cur, should_stop):
        repo = cur["repo"]
        status, body = self._http("GET", f"{HF}/api/models/{repo}?blobs=true", timeout=30)
        if status != 200:
            raise EngineError(f"Hugging Face did not list {repo} (HTTP {status})")
        files = choose_files(json.loads(body), cur["variant"], cur["repo"])
        folder = self._folder(repo)
        folder.mkdir(parents=True, exist_ok=True)
        total = sum(size for _, size in files)
        have = 0
        for rel, size in files:
            done, part = folder / Path(rel).name, folder / (Path(rel).name + ".part")
            have += size if done.exists() and done.stat().st_size == size else (part.stat().st_size if part.exists() else 0)
        need = total - have
        if self._free(folder) < need * 1.05:
            raise EngineError(f"not enough disk in {self.downloads}: needs {need / 1e9:.1f} GB more")
        for rel, size in files:
            name = Path(rel).name
            done, part = folder / name, folder / (name + ".part")
            if done.exists() and done.stat().st_size == size:
                continue
            if should_stop():
                part.unlink(missing_ok=True)
                return None
            start = part.stat().st_size if part.exists() else 0
            seen = [0]

            def sink(chunk, part=part):
                with part.open("ab") as f:
                    f.write(chunk)
                seen[0] += len(chunk)
                if seen[0] % (64 * CHUNK) < len(chunk) and should_stop():
                    raise _Stopped

            url = f"{HF}/{repo}/resolve/main/{urllib.parse.quote(rel)}"
            try:
                status, _ = self._http("GET", url, headers={"Range": f"bytes={start}-"} if start else {},
                                       timeout=60, sink=sink)
            except _Stopped:
                part.unlink(missing_ok=True)
                return None
            if status == 200 and start:  # the server ignored the range: the whole file came after the partial one
                whole = part.with_name(part.name + ".whole")
                with part.open("rb") as src, whole.open("wb") as dst:
                    src.seek(start)
                    shutil.copyfileobj(src, dst, CHUNK)  # streamed: never the whole file in memory
                whole.replace(part)
            if status not in (200, 206):
                raise EngineError(f"download of {name} failed (HTTP {status})")
            got = part.stat().st_size if part.exists() else 0
            if got != size:
                part.unlink(missing_ok=True)
                raise EngineError(f"download of {name} was {got} bytes, expected {size}")
            part.replace(done)
        return {"path": str(folder), "files": [Path(rel).name for rel, _ in files], "bytes": total}

    def delete(self, download):
        root, folder = self.downloads.resolve(), Path(download["path"]).resolve()
        if folder == root or root not in folder.parents:
            return  # only ever inside the downloads folder
        for name in download.get("files") or []:
            for path in (folder / name, folder / (name + ".part"), folder / (name + ".part.whole")):
                if path.resolve().parent == folder:
                    path.unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass

    # ---- the test server ----

    def _model_file(self, cur):
        folder = self._folder(cur["repo"])
        token = re.compile(rf"(?:^|[./-]){re.escape(cur['variant'])}(?=[.-])", re.IGNORECASE)
        files = sorted(p for p in folder.glob("*.gguf") if token.search(p.name) and "mmproj" not in p.name.lower())
        if not files:
            raise EngineError(f"the {cur['variant']} download of {cur['repo']} is missing")
        return files[0]

    def load(self, cur):
        self.release(cur)
        model = self._model_file(cur)
        argv = [arg.replace("{model}", str(model)).replace("{port}", str(self.port))
                for arg in shlex.split(self.launch)]
        self.downloads.mkdir(parents=True, exist_ok=True)
        log = self.downloads / ".test-server.log"
        with log.open("w") as out:
            self._proc = self.popen(argv, shell=False, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    start_new_session=True, env=child_env())
        deadline = self.clock() + self.load_timeout
        while self.clock() < deadline:
            if self._proc.poll() is not None:
                code = self._proc.returncode
                self._proc = None
                tail = " | ".join(log.read_text(errors="replace").strip().splitlines()[-3:])[-300:] if log.exists() else ""
                raise EngineError(f"the test server stopped while starting (exit {code}): {tail}")
            status, body = self._http("GET", self.test_base + "/v1/models", timeout=5)
            if status == 200:
                try:
                    ids = [m["id"] for m in json.loads(body).get("data") or []]
                except (ValueError, KeyError, TypeError, AttributeError):
                    ids = []
                if ids:
                    return next((i for i in ids if Path(i).stem == model.stem or i == model.stem), ids[0])
            self.sleep(2)
        self.release(cur)
        raise EngineError(f"the test server did not answer within {self.load_timeout} s")

    def _chat(self, cur, prompt, max_tokens):
        status, body = self._http("POST", self.test_base + "/v1/chat/completions", timeout=600, body={
            "model": cur.get("served") or "", "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 0})
        if status != 200:
            raise EngineError(f"the test server refused a request (HTTP {status})")
        return json.loads(body)

    def speed(self, cur):
        runs = []
        for _ in range(3):
            began = self.clock()
            reply = self._chat(cur, SPEED_PROMPT, 128)
            tps = (reply.get("timings") or {}).get("predicted_per_second")
            if not tps:
                tokens = (reply.get("usage") or {}).get("completion_tokens") or 0
                tps = tokens / max(self.clock() - began, 1e-6)
            runs.append(round(float(tps), 2))
        return {"tokens_per_second": statistics.median(runs), "runs": runs}

    def quality(self, cur, full):
        items = []
        for item_id, prompt, grade in (QUALITY_FULL if full else QUALITY_SHORT):
            text = self._chat(cur, prompt, 512)["choices"][0]["message"].get("content") or ""
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
            items.append({"id": item_id, "ok": bool(grade(text)), "answer": text[:80]})
        return {"passed": sum(1 for i in items if i["ok"]), "total": len(items), "items": items}

    def release(self, cur=None):
        proc, self._proc = self._proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)

    def close(self):
        """The end of a run: a test server still up is stopped."""
        self.release()


def from_settings(conf, s):
    """The engine for the saved settings (keys resolved through Hermes's own environment, never stored)."""
    from model_radar import settings as st
    from model_radar.net import secret_from_env
    t = s["testing"]
    machine = next((m for m in st.effective(conf, s)["slots"] if m["id"] == t["machine"]), {})
    live = machine.get("live") or {}
    server = t.get("server") or {}
    return LaunchEngine(test_url=server["url"], live_url=live.get("url"), launch=t["launch"], downloads=t["downloads"],
                        test_key=secret_from_env(server["key_env"]) if server.get("key_env") else None,
                        live_key=secret_from_env(live["key_env"]) if live.get("key_env") else None,
                        hf_token=secret_from_env("HF_TOKEN"))
