"""Normalize untrusted Markdown and remove common credential and contact patterns."""

import re
import unicodedata
from collections import Counter
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import yaml

URL = re.compile(r"""https?://[^\s<>"'\])}]+""", re.I)
RELATIVE_URL = re.compile(r"""(?<=\]\()(?:(?:\.{1,2})?/)[^\s<>"'\])}]*[?#][^\s<>"'\])}]*""")
MARKDOWN_LINK = re.compile(r"\]\(([^)\s]+)")
EMAIL = re.compile(r"(?i)(?<![A-Z0-9.!#$%&'*+/=?^_\x60{|}~-])(?:mailto:)?[A-Z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,128}@[A-Z0-9-]{1,63}(?:\.[A-Z0-9-]{1,63})+")
PHONE_URI = re.compile(r"(?i)\btel:\+?\d[\d(). -]{5,24}\d(?:;ext=\d+)?")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S)
TOKEN = re.compile(
    r"\b(?:gl(?:pat|rt|cbt|dt|ft|imt|ptt|soat)-[A-Za-z0-9_-]{12,}|"
    r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"(?:AIza|sk-(?:proj-)?)[-A-Za-z0-9_]{24,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{16,})\b"
)
AUTH = re.compile(r"(?i)\b(Bearer|Basic)\s+([A-Za-z0-9+/._~=-]{20,})\b")
ASSIGNMENT = re.compile(
    r"""(?im)(?:^|[\s,{])[\"']?(?:password|passwd|client[_-]?secret|api[_-]?key|access[_-]?token|"""
    r"""private[_-]?token|secret[_-]?key|aws[_-]?secret[_-]?access[_-]?key)[\"']?"""
    r"""[ \t]*[=:][ \t]*[\"']?([A-Za-z0-9+/._~=-]{8,})(?=[\s\"',;}]|$)"""
)
SIGNED_PARAMETER = re.compile(
    r"^(x-amz-|x-goog-|sig$|signature$|token$|.*_token$|api[_-]?key$|credential$|password$|code$)", re.I
)
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
FRONT_KEYS = {"title", "description", "date", "lastmod", "publishDate", "lang", "language", "slug", "url"}
ENGLISH_MARKERS = {"the", "and", "of", "you", "to", "this", "with", "for", "that", "is", "are", "our", "in"}


def scrub(value, tally):
    if value is None:
        return None
    text = unicodedata.normalize("NFC", str(value)).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    def masked(pattern, replacement, category, content):
        cleaned, count = pattern.subn(replacement, content)
        if count:
            tally[category] += count
        return cleaned

    text = masked(PRIVATE_KEY, "[REDACTED_PRIVATE_KEY]", "private_key", text)

    def clean_url(match):
        raw = match[0]
        try:
            url = urlsplit(raw)
        except ValueError:
            tally["unparseable_url"] += 1
            return "[REDACTED_URL]"
        if url.hostname in {"hooks.slack.com", "discord.com", "discordapp.com"} and (
            "/services/" in url.path or "/webhooks/" in url.path
        ):
            tally["webhook"] += 1
            return "[REDACTED_WEBHOOK]"
        if url.username or url.password:
            tally["url_userinfo"] += 1
        if url.query:
            params = parse_qsl(url.query, keep_blank_values=True)
            category = "signed_or_sensitive_url_query" if any(SIGNED_PARAMETER.match(key) for key, _ in params) else "url_query"
            tally[category] += 1
        if url.fragment:
            tally["url_fragment"] += 1
        netloc = url.netloc.rsplit("@", 1)[-1]
        return urlunsplit((url.scheme, netloc, url.path, "", ""))

    text = RELATIVE_URL.sub(clean_url, URL.sub(clean_url, text))
    text = masked(TOKEN, "[REDACTED_TOKEN]", "credential_token", text)
    text = masked(AUTH, r"\1 [REDACTED_AUTH_VALUE]", "authorization_value", text)

    def assignment(match):
        tally["credential_assignment"] += 1
        return match[0][:match.start(1) - match.start()] + "[REDACTED_CREDENTIAL]"

    text = ASSIGNMENT.sub(assignment, text)
    text = masked(PHONE_URI, "[REDACTED_PHONE]", "phone_uri", text)
    while EMAIL.search(text):
        text = masked(EMAIL, "[REDACTED_EMAIL]", "email_address", text)
    return text


def markdown(original, tally):
    source = original.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    front, status = {}, "absent"
    if source.startswith("---\n"):
        match = re.match(r"^---\n(.*?)\n(?:---|\.\.\.)(?:\n|$)", source, flags=re.S)
        if match:
            status = "invalid"
            source = source[match.end():]
            if len(match[1]) <= 131072:
                try:
                    parsed = yaml.safe_load(match[1])
                    if isinstance(parsed, dict):
                        status = "parsed"
                        front = {
                            key: clean for key in FRONT_KEYS
                            if isinstance(value := parsed.get(key), (str, int, float))
                            and (clean := scrub(value, tally).strip())
                        }
                        for key in ("date", "lastmod", "publishDate"):
                            value = parsed.get(key)
                            if hasattr(value, "isoformat"):
                                front[key] = value.isoformat()
                        if front.get("url", "").startswith("/"):
                            front["url"] = front["url"].split("?", 1)[0].split("#", 1)[0]
                except (yaml.YAMLError, ValueError, RecursionError):
                    pass
    return front, status, clean_body(source, tally)


def clean_body(text, tally):
    if text is None:
        return None
    visible = re.sub(r"<!--.*?(?:-->|$)", lambda match: "\n" * match[0].count("\n"), text, flags=re.S)
    return scrub(visible, tally).strip()


def headings_and_links(body):
    headings, path, code_fence = [], [], None
    for line_number, line in enumerate((body or "").splitlines(), 1):
        fence = FENCE.match(line)
        if fence:
            token = fence[1]
            if not code_fence:
                code_fence = token
            elif token[0] == code_fence[0] and len(token) >= len(code_fence):
                code_fence = None
            continue
        match = None if code_fence else HEADING.match(line)
        if match:
            level = len(match[1])
            label = match[2].strip()
            path = [(prior_level, prior_title) for prior_level, prior_title in path if prior_level < level]
            path.append((level, label))
            headings.append({"level": level, "title": label, "path": [title for _, title in path], "body_line": line_number})
    absolute = {match[0].rstrip(".,;:") for match in URL.finditer(body or "")}
    relative = {
        target for match in MARKDOWN_LINK.finditer(body or "")
        if (target := match[1].strip("<>")).startswith(("/", "./", "../", "#")) and not target.startswith("//")
    }
    return headings, sorted(absolute | relative)


def language(body, declared=None):
    if declared and re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*", declared):
        return declared.lower().replace("_", "-"), "declared"
    sample = (body or "")[:12000]
    letters = sum(char.isalpha() for char in sample)
    if letters < 24:
        return None, "insufficient_text"
    latin = sum(char.isascii() and char.isalpha() for char in sample)
    words = re.findall(r"\b[a-z]{2,}\b", sample.casefold())
    marker_count = sum(word in ENGLISH_MARKERS for word in words)
    if latin / letters >= 0.8 and marker_count >= max(4, len(words) // 20):
        return "en", "estimated_from_script_and_common_words"
    return None, "undetermined"
