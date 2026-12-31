"""The assistant that comes with the app: a program of its own, and a key that the person has from one model service. See docs/v1-builtin.md.

The key is only in this process, on the input of curl while it is checked, and in one variable of the program that uses it. It is never
written, logged, put into an argument or answered. Nothing here looks for keys, and nothing of the person's environment that could be
one is handed on.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from urllib.parse import urlsplit
import urllib.request

import health
import sessions
from sessions import Failed, Pi, Spent, failed, pi_command, private

BEARER = "Authorization: Bearer "
LOW, HIGH = ["low", "medium", "high", "xhigh", "max"], ["low", "high", "max"]
# From the documentation of each service in December 2026: ordinary interfaces that are paid by use, no plans for programming.
# provider: its name in the program. check: what costs nothing and needs the key. The first model is the default.
SERVICES = [
    dict(id="deepseek", name="DeepSeek", page="https://platform.deepseek.com/api_keys", provider="deepseek", variable="DEEPSEEK_API_KEY",
         base="https://api.deepseek.com", check="https://api.deepseek.com/user/balance", header=BEARER,
         models=[("deepseek-flash", "DeepSeek V4.1 Flash", HIGH), ("deepseek-v4-pro", "DeepSeek V4 Pro", ["high", "max"])]),
    dict(id="kimi", name="Kimi", page="https://platform.kimi.com/console/api-keys", provider="moonshotai-cn", variable="MOONSHOT_API_KEY",
         base="https://api.moonshot.cn/v1", check="https://api.moonshot.cn/v1/users/me/balance", header=BEARER,
         models=[("kimi-k3.1-pro", "Kimi K3.1 Pro", HIGH), ("kimi-k3.1-pro-highspeed", "Kimi K3.1 Pro Highspeed", HIGH)]),
    # The program knows only the plans of these two, so their models are written out. Without a level they answer without thinking first.
    dict(id="qwen", name="通义千问", page="https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key", provider="qwen", variable="DASHSCOPE_API_KEY",
         base="https://dashscope.aliyuncs.com/compatible-mode/v1", check="https://dashscope.aliyuncs.com/compatible-mode/v1/models", header=BEARER,
         own=dict(thinkingFormat="qwen", supportsReasoningEffort=False),
         models=[("qwen4-max", "Qwen4 Max", []), ("qwen3.7-plus", "Qwen3.7 Plus", []), ("qwen3.8-flash", "Qwen3.8 Flash", [])]),
    # No list of models is documented here. A wrong key is refused at every address, so "not found" means that this one was let in.
    dict(id="zhipu", name="智谱", page="https://bigmodel.cn/usercenter/proj-mgmt/apikeys", provider="zhipu", variable="ZHIPU_API_KEY",
         base="https://open.bigmodel.cn/api/paas/v4", check="https://open.bigmodel.cn/api/paas/v4/models", header=BEARER, enters=404,
         own=dict(thinkingFormat="zai", supportsReasoningEffort=True),
         models=[("glm-5.4", "GLM-5.4", HIGH), ("glm-5.3-flash", "GLM-5.3 Flash", HIGH)]),
    dict(id="minimax", name="MiniMax", page="https://platform.minimax.cn/user-center/basic-information/interface-key", provider="minimax-cn",
         variable="MINIMAX_CN_API_KEY", base="https://api.minimax.cn/anthropic", check="https://api.minimax.cn/v1/models", header=BEARER,
         models=[("MiniMax-M4", "MiniMax M4", LOW), ("MiniMax-M4-Highspeed", "MiniMax M4 Highspeed", LOW), ("MiniMax-M3.1-Flash", "MiniMax M3.1 Flash", LOW)]),
    dict(id="openai", name="OpenAI", page="https://platform.openai.com/settings/organization/api-keys", provider="openai", variable="OPENAI_API_KEY",
         base="https://api.openai.com/v1", check="https://api.openai.com/v1/models", header=BEARER,
         models=[("gpt-6.2-sol", "GPT-6.2 Sol", LOW), ("gpt-6.1-terra", "GPT-6.1 Terra", LOW), ("gpt-6.3-astra", "GPT-6.3 Astra", LOW)]),
    dict(id="gemini", name="Gemini", page="https://aistudio.google.com/apikey", provider="google", variable="GEMINI_API_KEY",
         base="https://generativelanguage.googleapis.com/v1beta", check="https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
         header="x-goog-api-key: ",
         models=[("gemini-4-neon", "Gemini 4 Neon", LOW[:4]), ("gemini-4-hydrogen", "Gemini 4 Hydrogen", LOW[:4])]),
    dict(id="openrouter", name="OpenRouter", page="https://openrouter.ai/settings/keys", provider="openrouter", variable="OPENROUTER_API_KEY",
         base="https://openrouter.ai/api/v1", check="https://openrouter.ai/api/v1/key", header=BEARER,
         models=[("z-ai/glm-5.4", "GLM-5.4", HIGH), ("deepseek/deepseek-v4.1-flash", "DeepSeek V4.1 Flash", HIGH), ("moonshotai/kimi-k3.1-pro", "Kimi K3.1 Pro", HIGH)]),
]
# The longest answer. Some services set money aside for all of it, or count it against a limit, and the program would ask for a million.
MOST = 65536
# It stands in a header that curl reads, so nothing that could end the line or the quotes.
KEY = re.compile(r"[!#-\[\]-~]{1,512}")
FUNDS = re.compile(r"insufficient.{0,3}(?:balance|quota|credit|funds)|balance is insufficient|credit.?balance|credits? (?:are |is )?(?:depleted|exhausted)"
                   r"|exceeded.current.quota|current quota|payment.required|arrearage|in good standing|\b402\b|\b1113\b|\(1008\)|余额|欠费", re.I)
REGION = re.compile(r"(?:country|region|territory|location)\b.{0,40}\bnot (?:supported|available)|not available in your (?:region|country)|unsupported_country", re.I)
REFUSED = re.compile(r"\b401\b|(?:invalid|incorrect).{0,12}(?:api.?key|authentication|token)|api.?key.{0,4}(?:not valid|invalid)|authentication.{0,3}(?:fail|error)"
                     r"|unauthori[sz]ed|\(1004\)|\(2049\)", re.I)
# A key may be made for asking models only.
NARROW = re.compile(r"missing scopes|insufficient permissions", re.I)
SAY = {"refused": "{} 不接受这个密钥。看看有没有复制完整，然后再保存。", "funds": "{} 的余额不足。充值后再保存一次。",
       "region": "{} 不能在你所在的地区使用。换一家服务，或换个网络再试。", "offline": "连不上 {}。检查网络或代理，然后再保存。",
       "service": "{} 暂时没有回应。过一会儿再保存一次。"}
# What the program may know of the environment. Proxies are added, see surroundings.
KEPT = ("TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "USER", "LOGNAME", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS")

# The one of this app. A server that an assistant started has none.
HERE = None


def begin(folder, curl="/usr/bin/curl", at=""):
    """Only the app calls this. Without BC_RUNTIME there is no such assistant."""
    global HERE
    program = os.environ.pop("BC_RUNTIME", "")
    try:
        HERE = Runtime(folder, program, curl, at) if program else None
    except OSError as error:
        HERE = None
        print(f"runtime: {error}", file=sys.stderr)  # A full disk takes nothing else away.
    return HERE


def meaning(text):
    """What a service complains about, in a word, or ""."""
    return next((word for word, sign in (("region", REGION), ("funds", FUNDS), ("refused", REFUSED)) if sign.search(text)), "")


def surroundings():
    """An environment that is written down here, not the person's without something: any program may have put a key into that."""
    found = {k: os.environ[k] for k in KEPT if k in os.environ}
    # Also those of the system settings, which neither curl nor the program looks at.
    proxies = urllib.request.getproxies()
    for scheme in ("http", "https"):
        if proxies.get(scheme):
            found[f"{scheme}_proxy"] = found[f"{scheme.upper()}_PROXY"] = proxies[scheme]
    found["no_proxy"] = found["NO_PROXY"] = ",".join(filter(None, (proxies.get("no"), "localhost,127.0.0.1")))
    return dict(found, PATH="/usr/bin:/bin")


def verdict(one, status, body):
    """What the answer to a check says about the key: a word of SAY, or "" when it is good."""
    if status == 200:
        try:
            told = json.loads(body)
            told = told.get("data") if isinstance(told.get("data"), dict) else told
        except (ValueError, AttributeError):
            return "service"
        left = [told.get(k) for k in ("available_balance", "limit_remaining")]
        return "funds" if told.get("is_available") is False or any(isinstance(n, (int, float)) and n <= 0 for n in left) else ""
    if status == one.get("enters") or NARROW.search(body):
        return ""
    return meaning(body) or {401: "refused", 402: "funds", 403: "refused"}.get(status, "service")


class Runtime:
    def __init__(self, folder, program, curl="/usr/bin/curl", at=""):
        # at: another address for all services, for tests.
        self.folder, self.program, self.curl, self.at = Path(folder), program, curl, at
        self.lock = threading.Lock()
        self.service, self.key, self.checking, self.failed, self.say = None, "", False, "", ""
        # Counts what a person did, so that an answer that comes too late changes nothing.
        self.turn, self.live = 0, set()
        self.settle()

    def address(self, url):
        return self.at + url[len("https://") + len(urlsplit(url).netloc):] if self.at else url

    def settle(self):
        """Its own folder, with the addresses and the names of the variables."""
        providers = {}
        for one in SERVICES:
            providers[one["provider"]] = told = dict(baseUrl=self.address(one["base"]), apiKey="$" + one["variable"])
            if "own" in one:
                told |= dict(name=one["name"], api="openai-completions", models=[
                    dict(id=id_, name=name, reasoning=True, contextWindow=1000000, maxTokens=MOST,
                         compat=dict(one["own"], supportsStore=False, supportsDeveloperRole=False, maxTokensField="max_tokens"),
                         thinkingLevelMap={x: x if x in levels else None for x in ("minimal", *LOW)}) for id_, name, levels in one["models"]])
            else:
                told["modelOverrides"] = {id_: dict(maxTokens=MOST) for id_, _, _ in one["models"]}
        text, path = json.dumps(dict(providers=providers), ensure_ascii=False, indent=1), self.folder / "models.json"
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            fresh = path.with_name(f".{os.getpid()}")
            fresh.write_text(text, encoding="utf-8")
            os.replace(fresh, path)

    # ---- what is known ----

    def state(self):
        with self.lock:
            return dict(services=[{k: one[k] for k in ("id", "name", "page")} for one in SERVICES], service=self.service["id"] if self.service else "",
                        ready=bool(self.key), checking=self.checking, failed=self.failed, say=self.say)

    def health(self):
        """As one of the states in health.py."""
        return "broken" if not os.access(self.program, os.X_OK) else "" if self.key else "key"

    def models(self):
        one = self.service
        return [dict(id=f"{one['provider']}/{id_}", name=name, levels=list(levels), level=next(iter(levels), ""))
                for id_, name, levels in one["models"]] if one else []

    # ---- what a person does ----

    def set(self, service, key, check):
        one = next(s for s in SERVICES if s["id"] == service)
        with self.lock:
            self.turn += 1
            self.checking, self.failed, self.say = check, "", ""
            if not check:
                self.service, self.key = one, key
                return
            threading.Thread(target=self.check, args=(self.turn, one, key), daemon=True).start()

    def check(self, turn, one, key):
        """The key from before stays in use until this one is known to be good."""
        try:
            wrong = self.ask(one, key)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            wrong = "service"  # Not even the kind of the error is written down: it may quote what was sent.
        with self.lock:
            if turn != self.turn:
                return
            self.checking, self.failed, self.say = False, wrong, SAY[wrong].format(one["name"]) if wrong else ""
            if not wrong:
                self.service, self.key = one, key

    def ask(self, one, key):
        """One question that costs nothing. curl knows the certificates of this Mac, and gets the key on its input. It follows no redirect."""
        done = subprocess.run([self.curl, "-q", "-s", "--proto", "=http,https" if self.at else "=https", "--connect-timeout", "10", "--max-time", "25",
                               "--max-filesize", str(8 << 20), "-w", "\\n%{http_code}", "-K", "-", self.address(one["check"])],
                              input=f'header = "{one["header"]}{key}"\n'.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd=private("page"), env=surroundings(), timeout=40)
        if done.returncode:
            return "offline"
        body, _, status = done.stdout.decode(errors="replace").rpartition("\n")
        return verdict(one, int(status), body)

    def forget(self):
        with self.lock:
            self.turn += 1
            self.service, self.key, self.checking, self.failed, self.say = None, "", False, "", ""

    def end(self):
        """End every program that has a key."""
        with self.lock:
            live, self.live = self.live, set()
        for one in live:
            one.close()

    # ---- what a program does ----

    def refused(self, key):
        """The service no longer takes this key. The app keeps its copy, so that the next start may try it again."""
        with self.lock:
            if key == self.key:
                self.key, self.failed = "", "refused"
                self.say = f"{self.service['name']} 不接受这个密钥了，请重新填写。"


class Builtin(Pi):
    """One conversation with the program of the app."""
    name = "builtin"

    def __init__(self, model, level):
        here = HERE
        with here.lock:
            if not here.key:
                error = failed(Failed, "key", self.name)
                error.args = (here.say or str(error),)
                raise error
            self.here, self.key, self.service = here, here.key, here.service
            if not model.startswith(self.service["provider"] + "/"):
                raise Failed(f"内置现在用的是 {self.service['name']}，没有原来的模型。请重新提出需求。")
            env = dict(surroundings(), HOME=str(here.folder), PI_CODING_AGENT_DIR=str(here.folder), PI_OFFLINE="1", PI_TELEMETRY="0", PI_SKIP_VERSION_CHECK="1")
            env[self.service["variable"]] = self.key
            try:
                self.begin(pi_command(here.program, model, level or "off"), private("page"), env)
            except OSError:
                raise failed(Failed, "broken", self.name) from None
            here.live.add(self)

    def explain(self, text, code=None):
        name, wrong = self.service["name"], meaning(text)
        if wrong == "refused":
            self.here.refused(self.key)
            error = Failed(f"{name} 不接受这个密钥。在模型菜单里重新填写，然后点「重试」。")
            error.state = "out"
            return error
        if wrong == "funds":
            error = Spent(f"{name} 的余额或额度用完了。充值后点「重试」。")
            error.state = "limited"
            return error
        if wrong == "region":
            return Failed(f"{name} 不能在你所在的地区使用。在模型菜单里换一家服务，或换个网络再试。")
        return sessions.explain(self.name, self.clean(text), code)

    def clean(self, text):
        """A complaint without the key, or parts of it, which some services quote."""
        return re.sub(r"\S*\*{2,}\S*|\bsk-\S+|[\w-]{24,}", "…", text.replace(self.key, "…"))

    def close(self):
        with self.here.lock:
            self.here.live.discard(self)
        super().close()
