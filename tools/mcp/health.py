"""How the assistants on this computer are, and what a person is told about it: one sentence, and one step they can take.

A command for the terminal is only shown. Nothing here installs, updates or signs in, and nothing reads credentials: the programs'
own commands say how they are.
"""
import re
import shutil
import subprocess
import time

NAMES = {"agy": "反重力", "codex": "Codex", "claude": "Claude Code", "pi": "Pi", "builtin": "内置"}
# Only listed when it is there, and only used when a person chooses it.
EXTRA = ("pi",)
SIGNED_OUT = re.compile(r"not logged in|please run /login|log ?in again|codex login|agy login|sign in|\b401\b|unauthorized|authentication"
                        r"|invalid api key|oauth token|no api key found|use /login", re.I)
LIMITED = re.compile(r"\b429\b|rate.?limit|too many requests|resource.?exhausted|exhausted your|overloaded|\b503\b|quota|usage limit", re.I)
# Waiting a moment does not help here.
SPENT = re.compile(r"usage limit|check your plan|insufficient_quota|out of credits", re.I)
OFFLINE = re.compile(r"no such host|could ?n.t resolve|name resolution|\bdns\b|network (?:is |was )?(?:unreachable|down|changed|error)|no route to host|not connected to the internet"
                     r"|waiting for network|connection (?:reset|refused|closed|aborted|error|lost)|stream disconnected|error sending request|i/o timeout|broken pipe"
                     r"|\b(?:ENOTFOUND|ECONN\w+|ENETUNREACH|ETIMEDOUT)\b", re.I)
# This server uses commands and options that an old version does not know.
OLD = re.compile(r"unexpected argument|unrecognized (?:subcommand|option|argument)|unknown (?:flag|command|option|subcommand|feature)|flags? provided but not defined"
                 r"|requires a newer version|no longer supported", re.I)
RESET = re.compile(r"\b(?:in|after)\s+((?:\d+(?:\.\d+)?\s*(?:days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|[dhms])(?![a-z])[\s,]*(?:and\s+)?)+)", re.I)
UNIT = dict(d=86400, h=3600, m=60, s=1)
# A limit that ends sooner than this is waited for.
SOON = 120
INSTALL = "curl -fsSL https://antigravity.google/cli/install.sh | bash"
# Where each assistant's maker says how to install it and sign in.
GUIDES = {"codex": "https://developers.openai.com/codex/cli/", "agy": "https://antigravity.google/docs/cli/install"}
SHORT = dict(missing="没有安装", out="还没有登录", limited="额度用完了", offline="连不上服务", old="版本太旧", node="缺少 Node.js", broken="打不开", key="未填密钥")
# The one that comes with the app needs no terminal: what is wrong, and what helps.
OWN = dict(key=("内置还没有填密钥。", "在模型菜单里选「内置」，填入一家服务的密钥。"), out=("内置的密钥不能用了。", "在模型菜单里重新填写。"),
           limited=("内置的余额或额度用完了。", "充值后再试。"), offline=("内置连不上它的服务。", "检查网络或代理，连上后再试。"),
           mute=("内置没有回应。", "过一会儿再试。"), broken=("内置打不开。", "重新安装 Blood Canvas 后再试。"))


def entry(agent):
    """The command that signs in, and what to do in it. Pi has many services, so the person picks one there."""
    return ("pi", "，再输入 /login") if agent == "pi" else (f"{agent} login", "")


def brief(state, agent):
    """Beside its name in the list of models. Only here is somebody told how to sign in to one that is not needed."""
    if state == "out" and agent in EXTRA:
        command, more = entry(agent)
        return f"未登录：终端运行 {command}{more.replace('再', '')}"
    return SHORT.get(state, "")


def mend(state, agent):
    """The command that mends this one assistant, or "" where no command does."""
    if agent == "builtin":
        return ""
    if state == "missing":
        return INSTALL if agent == "agy" else ""
    return {"out": entry(agent)[0], "old": f"{agent} update", "broken": agent}.get(state, "")


def spaced(agent):
    """The name as it stands before Chinese words."""
    name = NAMES[agent]
    return name if name[-1] > "\x7f" else name + " "


def among(agent):
    """The name as it stands between Chinese words."""
    name = NAMES[agent]
    return name if name[-1] > "\x7f" else f" {name} "


def reset(text):
    """In how many seconds the service says that the limit ends, or None."""
    found = RESET.search(text)
    return found and sum(float(n) * UNIT[u.lower()] for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", found.group(1), re.I))


def meaning(text, code):
    """What a program's answer about itself means: a state, "" when it is well, "?" when nobody knows."""
    if not code:
        return ""
    if code < 0 or code in (126, 127):
        return "broken"
    for state, words in (("out", SIGNED_OUT), ("offline", OFFLINE), ("old", OLD)):
        if words.search(text):
            return state
    return "?"


def starts(exe, **how):
    """Whether the program can do as much as tell its version."""
    try:
        return subprocess.run([exe, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=20, **how).returncode == 0
    except subprocess.TimeoutExpired:
        # A busy computer is no fault of the program.
        return True
    except OSError:
        return False


def lacks_node(exe):
    """Codex from npm is a script, and without Node.js it only ends with an error."""
    try:
        with open(exe, "rb") as program:
            return b"node" in program.readline(200) and not shutil.which("node")
    except OSError:
        return False


def network():
    """False when the system says that there is no network at all. Sends nothing."""
    exe = shutil.which("scutil")
    if not exe:
        return True
    try:
        told = subprocess.run([exe, "--nwi"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    return "Network information" not in told or bool(re.search(r"Network interfaces:[ \t]*\S", told))


def when(until):
    left = (until or 0) - time.time()
    for size, name in ((86400, "天"), (3600, "小时"), (60, "分钟")):
        if left >= size:
            return f"，约 {int(left // size)} {name}后恢复"
    return ""


def words(state, agent, until=None, others=()):
    """What to say when nothing can be drawn. `others`: the state of every assistant that cannot help either."""
    if agent == "builtin":
        say, step = OWN.get(state, OWN["broken"])
        return dict(state=state, say=say, step=step, command="")
    name, others = spaced(agent), dict(others)
    also = [a for a, s in others.items() if s == state and a != agent]
    names = name + "".join(f"和 {spaced(a)}" for a in also)
    command, step = "", ""
    if state == "missing":
        say = "这台 Mac 上没有找到反重力或 Codex，画图要用其中一个。"
        command, step = INSTALL, "在终端运行下面这行，装好后这里会自动接上。"
    elif state == "out":
        say = f"{names}都还没有登录。" if also else f"{name}还没有登录。"
        command, more = entry(agent)
        step = "登录一个就行：在终端运行下面这行，完成后这里会自动接上。" if also else f"在终端运行下面这行{more}，登录后这里会自动接上。"
    elif state == "limited":
        say = f"{name}的额度用完了{when(until)}。"
        other = next((a for a, s in others.items() if s == "out"), "")
        command = f"{other} login" if other else ""
        step = f"不想等的话，在终端运行下面这行，登录后改用 {NAMES[other]}。" if other else "恢复后直接发送，写好的话会留着。"
    elif state == "offline":
        say, step = f"{name}连不上它的服务。", "检查网络或代理，连上后这里会自动恢复。"
    elif state == "node":
        say, step = f"{name}需要 Node.js，这台 Mac 上没有找到。", "从 nodejs.org 安装，装好后这里会自动接上。"
    elif state == "old":
        say = f"{name}的版本太旧，画不了图。"
        command, step = f"{agent} update", "在终端运行下面这行，更新后这里会自动接上。"
    else:
        say = f"{name}打不开，一启动就退出。"
        command, step = agent, "在终端运行下面这行，看它提示什么。修好后这里会自动接上。"
    return dict(state=state, say=say, step=step, command=command)


def alone(state, agent):
    """The same where only this one is there, which is used only when it is chosen. The others can still be installed."""
    told, more = words(state, agent), entry(agent)[1] if state == "out" else ""
    mended = f"在终端运行 {told['command']}{more}。" if told["command"] else ""
    return dict(words("missing", "agy"), say=f"{told['say']}{mended}也可以装反重力或 Codex 来画。", step="要装反重力，就在终端运行下面这行，装好后这里会自动接上。")


def unplugged():
    return dict(state="offline", say="现在没有网络，画图需要联网。", step="连上网络后这里会自动恢复，写好的话会留着。", command="")


def waits(state):
    """Beside a request that goes on by itself."""
    return "没有网络，连上后自动继续" if state == "offline" else "助手正忙，稍后自动继续"


def failure(state, agent, until=None):
    """The same for a request that failed, where trying again is one press away."""
    if agent == "builtin":
        told = words(state, agent)
        return told["say"] + told["step"]
    if state == "limited":
        return words(state, agent, until)["say"] + "恢复后点「重试」。"
    if state == "offline":
        return f"连不上{' ' * (NAMES[agent][0] <= chr(127))}{NAMES[agent]}。检查网络后点「重试」。"
    if state == "mute":
        return f"{spaced(agent)}没有回应。在终端运行 {agent} 看它是否正常，然后点「重试」。"
    told = words(state, agent)
    more = entry(agent)[1] if state == "out" else ""
    return told["say"] + (f"在终端运行 {told['command']}{more}，然后点「重试」。" if told["command"] else "解决后点「重试」。")
