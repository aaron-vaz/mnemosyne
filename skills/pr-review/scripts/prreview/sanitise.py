"""Removes links, markup, mentions, invisible characters and secrets before the host reads anything."""
from __future__ import annotations

import importlib.util
import re
import unicodedata
from pathlib import Path

LEAKCHECK = Path(__file__).resolve().parents[4] / "kb" / "leakcheck" / "leakcheck.py"
# the other leakcheck detectors (hosts, addresses, e-mail, paths) would mangle code and the repo path
SECRET_DETECTORS = frozenset(("private-key", "github-token", "github-pat", "anthropic-key", "openai-key",
                              "aws-key", "slack-token", "google-key", "session-url"))
REDACTED = "[redacted]"
NO_LINK = "[link removed]"


def _load_detectors() -> list:
    # import is free of side effects; only load_builtin() is used, which reads no private config
    spec = importlib.util.spec_from_file_location("pr_review_leakcheck", LEAKCHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [pattern.rx for pattern in module.load_builtin() if pattern.name in SECRET_DETECTORS]


_DETECTORS = _load_detectors()

_LOCAL_SECRETS = (
    # the whole key block, not only the header line that leakcheck matches
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}=*"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}"),
)

_HTML_NAMES = (
    "a|abbr|address|area|article|aside|audio|b|base|bdi|bdo|blockquote|body|br|button|canvas|caption|cite|"
    "code|col|colgroup|data|datalist|dd|del|details|dfn|dialog|div|dl|dt|em|embed|fieldset|figcaption|figure|"
    "footer|form|h[1-6]|head|header|hr|html|i|iframe|img|input|ins|kbd|label|legend|li|link|main|map|mark|"
    "math|menu|meta|meter|nav|noscript|object|ol|optgroup|option|output|p|picture|pre|progress|q|rp|rt|ruby|"
    "s|samp|script|section|select|small|source|span|strong|style|sub|summary|sup|svg|table|tbody|td|template|"
    "textarea|tfoot|th|thead|time|title|tr|track|u|ul|var|video|wbr"
)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_TAG = re.compile(r"</?(?:" + _HTML_NAMES + r")(?=[\s/>])[^<>]*>", re.I)
_TARGET = r"\((?:[^()\n]|\([^()\n]*\))*\)"
_LINK = re.compile(r"!?\[((?:[^\[\]]|\[[^\[\]]*\])*)\](?:(" + _TARGET
                   + r")|\[([^\[\]\n]*)\])")
# brackets are also code, so only a target that looks like a link counts
_HREF = r"(?:#|www\.|[^\s()<>]*[:/])[^\s<>]*"
_LINK_TARGET = re.compile(r"\(\s*<?" + _HREF)
_DEFINITION = re.compile(r"(?m)^[ \t>]*\[([^\]\n]+)\]:[ \t]*<?" + _HREF
                         + r"(?:[ \t]+[\"'(].*)?[ \t]*$")
_AUTOLINK = re.compile(r"<(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*|[^\s<>@]+@[^\s<>@]+)>")
_URL = re.compile(r"(?i)(?:\b[a-z][a-z0-9+.-]{1,31}://|\bwww\.|\b(?:mailto|javascript|vbscript):(?=\S)|"
                  r"\bdata:(?=[a-z]+/))(?:[^\s<>\"'`()\]]|\([^\s<>()]*\))*")
# chr(0xFF20) is the full-width at sign
_MENTION = re.compile("(?<![A-Za-z0-9_])[@" + chr(0xFF20) + "](?=[A-Za-z0-9_])")
# Unicode categories alone miss these characters that render as nothing
_BLANK = frozenset(map(chr, (0x34F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0)))
_LINE_BREAKS = frozenset(map(chr, (0x0B, 0x0C, 0x0D, 0x85, 0x2028, 0x2029)))


def _invisible(char: str) -> bool:
    if char in _BLANK or unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co"):
        return True
    return 0xFE00 <= ord(char) <= 0xFE0F or 0xE0000 <= ord(char) <= 0xE0FFF


def _visible(text: str) -> str:
    out = []
    for char in text.replace("\r\n", "\n"):
        if char in "\n\t":
            out.append(char)
        elif char in _LINE_BREAKS:
            out.append("\n")
        elif not _invisible(char):
            out.append(char)
    return "".join(out)


def _redact(text: str, secrets: list) -> str:
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    for rx in _LOCAL_SECRETS + tuple(_DETECTORS):
        text = rx.sub(REDACTED, text)
    return text


def _strip_links(text: str, refs: set) -> str:
    refs.update(label.lower() for label in _DEFINITION.findall(text))

    def unwrap(match):
        label, target, ref = match.groups()
        if target is not None:
            return label if _LINK_TARGET.match(target) else match.group()
        return label if (ref or label).lower() in refs else match.group()

    # to the end before _URL, which would otherwise break the targets of outer links
    while True:
        before = text
        text = _LINK.sub(unwrap, text)
        if text == before:
            return _DEFINITION.sub("", text)


def _strip_markup(text: str) -> str:
    refs: set = set()
    # repeated, because a removal can join the halves of another construct
    while True:
        before = text
        # an opener without an end stays readable and cannot hide the rest
        text = _COMMENT.sub("", text).replace("<!--", "")
        text = _AUTOLINK.sub(NO_LINK, text)
        text = _TAG.sub("", text)
        text = _strip_links(text, refs)
        text = _URL.sub(NO_LINK, text)
        if text == before:
            return text


def _clean_text(text: str, secrets: list) -> str:
    text = _redact(_visible(text), secrets)
    text = _MENTION.sub("(at)", _strip_markup(text))
    # again: stripping can reassemble a token that was split by markup
    return _redact(text, secrets)


def clean(obj, secrets: list):
    literals = sorted((secret for secret in secrets if secret), key=len, reverse=True)

    def walk(value):
        if isinstance(value, str):
            return _clean_text(value, literals)
        if isinstance(value, dict):
            return {walk(key): walk(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [walk(item) for item in value]
        return value

    return walk(obj)
