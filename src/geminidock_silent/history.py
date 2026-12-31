"""Strict Gemini 1.29.3 TextPattern projection for single-line managed replies."""

import re

from .contracts import DockError, digest

ROLE = re.compile(
    r"(?P<user>你说|您说|你发送了|You said)|(?P<copy>复制提示|Copy prompt)|(?P<model>Gemini 说|Gemini said|Gemini says)",
    re.IGNORECASE,
)
RECEIPT = re.compile(r"(?m)^[ \t]*(GD_(?:OK|ERROR) [0-9a-f]{32})[ \t]*$")


def normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\u200b", "")


def reply_block(text, marker):
    receipts = list(RECEIPT.finditer(text))
    if not receipts:
        return None
    if len(receipts) != 1:
        raise DockError("MESSAGE_AMBIGUOUS")
    match = receipts[0]
    answer = text[: match.start()].strip().splitlines()
    tail = text[match.end() :].lstrip("\n\t ")
    if (
        len(answer) != 1
        or not answer[-1].strip()
        or not match[1].endswith(" " + marker)
        or marker in tail
        or (tail and not tail.startswith("\ufffc"))
    ):
        raise DockError("MESSAGE_AMBIGUOUS")
    return answer[-1].strip() + "\n" + match[1]


def exact_user(text, user, copy, pos, prompt):
    if not user.end() <= pos or pos + len(prompt) > copy.start():
        return False
    # The native accessibility heading includes an ellipsized summary before
    # the actual body. Only the complete body can establish message identity.
    prefix = text[user.end() : pos]
    suffix = text[pos + len(prompt) : copy.start()]
    return (not prefix or prefix.endswith("\n")) and re.fullmatch(
        r"\s*(?:\ufffc\s*(?:展开|收起|Expand|Collapse)?\s*)?", suffix, re.IGNORECASE
    ) is not None


def projection(text, history, current=None, *, generating=False):
    """Prove every committed pair, then return only the new turn. Never infer missing history."""
    text = normalize(text)
    # Mask the known prompt bodies before splitting, including any words that resemble UI labels.
    expected = [*history, *([current] if current else [])]
    locations = []
    masked = text
    for row in expected:
        prompt = row["prompt"]
        pos = text.find(prompt)
        if pos >= 0:
            if text.find(prompt, pos + len(prompt)) >= 0:
                raise DockError("DUPLICATE_DETECTED")
            masked = masked.replace(prompt, " " * len(prompt))
        locations.append(pos)
    roles = list(ROLE.finditer(masked))
    kinds = [r.lastgroup for r in roles]
    anchor = None
    for i, row in enumerate(history):
        k = 3 * i
        if kinds[k : k + 3] != ["user", "copy", "model"]:
            raise DockError("SESSION_DIVERGED")
        user, copy, model = roles[k : k + 3]
        pos = locations[i]
        if not exact_user(text, user, copy, pos, row["prompt"]):
            raise DockError("SESSION_DIVERGED")
        end = roles[k + 3].start() if len(roles) > k + 3 else len(text)
        try:
            answer = reply_block(text[model.end() : end], row["marker"])
        except DockError:
            raise DockError("SESSION_DIVERGED") from None
        if answer != row["answer"] + "\nGD_OK " + row["marker"]:
            raise DockError("SESSION_DIVERGED")
        anchor = digest(answer.rpartition("\n")[0])
    if history and anchor != history[-1]["last_turn_hash"]:
        raise DockError("SESSION_DIVERGED")
    k = 3 * len(history)
    rest = kinds[k:]
    if not current:
        if rest:
            raise DockError("SESSION_DIVERGED")
        return anchor, []
    if not rest:
        return anchor, []
    pos = locations[-1]
    if rest == ["user"] and (generating or pos >= 0):
        return anchor, []
    if rest not in (["user", "copy"], ["user", "copy", "model"]):
        raise DockError("SESSION_DIVERGED")
    prompt = current["prompt"]
    if not exact_user(text, roles[k], roles[k + 1], pos, prompt):
        raise DockError("MESSAGE_AMBIGUOUS")
    blocks = [{"role": "user", "text": prompt}]
    if not generating and len(rest) == 3:
        answer = reply_block(text[roles[-1].end() :], current["marker"])
        if answer:
            blocks.append({"role": "assistant", "text": answer})
    return anchor, blocks
