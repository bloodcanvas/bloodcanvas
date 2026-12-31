"""Where a line of Chinese may break without splitting a word."""
import ctypes
from functools import lru_cache
import re
import sys

HAN = r"\u3400-\u9fff"


class Range(ctypes.Structure):
    _fields_ = [("at", ctypes.c_long), ("count", ctypes.c_long)]


def system():
    """The word finder that macOS brings. Return a function from text to words, or None elsewhere."""
    if sys.platform != "darwin":
        return None
    try:
        lib = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ref = ctypes.c_void_p
        for name, result, takes in (
                ("CFStringCreateWithBytes", ref, [ref, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32, ctypes.c_bool]),
                ("CFLocaleCreate", ref, [ref, ref]), ("CFRelease", None, [ref]),
                ("CFStringTokenizerCreate", ref, [ref, ref, Range, ctypes.c_ulong, ref]),
                ("CFStringTokenizerAdvanceToNextToken", ctypes.c_ulong, [ref]),
                ("CFStringTokenizerGetCurrentTokenRange", Range, [ref])):
            getattr(lib, name).restype, getattr(lib, name).argtypes = result, takes

        def string(text):
            data = text.encode("utf-16-le")
            return lib.CFStringCreateWithBytes(None, data, len(data), 0x14000100, False)  # UTF-16, little end first.
        chinese = lib.CFLocaleCreate(None, string("zh-Hans"))
    except (OSError, AttributeError):
        return None

    def words(text):
        data, found = text.encode("utf-16-le"), []
        made = string(text)
        finder = lib.CFStringTokenizerCreate(None, made, Range(0, len(data) // 2), 4, chinese)
        while lib.CFStringTokenizerAdvanceToNextToken(finder):
            r = lib.CFStringTokenizerGetCurrentTokenRange(finder)
            found.append(data[2 * r.at:2 * (r.at + r.count)].decode("utf-16-le"))
        lib.CFRelease(finder)
        lib.CFRelease(made)
        return found
    return words


FIND = system()


@lru_cache(4096)
def words(run):
    """The words of a run of Chinese. Characters the word list does not know are kept with each other, or with the word before."""
    if len(run) < 3:
        return (run,)
    # Without a word list, two and two from the end: most words are that long.
    found = FIND(run) if FIND else [w for w in (run[:len(run) % 2], *re.findall("..", run[len(run) % 2:])) if w]
    if "".join(found) != run:
        return tuple(run)
    joined, alone = [], []

    def settle():
        if len(alone) > 4:
            joined.extend(alone)
        elif len(alone) == 1 and joined:
            joined[-1] += alone[0]
        elif alone:
            joined.append("".join(alone))
        alone.clear()
    for word in found:
        if len(word) == 1:
            alone.append(word)
        else:
            settle()
            joined.append(word)
    settle()
    if len(joined) > 1 and len(joined[0]) == 1:
        joined[:2] = [joined[0] + joined[1]]
    return tuple(joined)


def breaks(text):
    """The places in a text that are inside a word."""
    inside = set()
    for run in re.finditer(f"[{HAN}]+", text):
        at = run.start()
        for word in words(run[0]):
            inside.update(range(at + 1, at + len(word)))
            at += len(word)
    for unit in re.finditer(rf"\d ?[{HAN}]", text):
        inside.add(unit.end() - 1)  # A number and what it counts.
        if unit[0][1] == " ":
            inside.add(unit.end() - 2)
    return inside
