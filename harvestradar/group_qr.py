"""Spot "join our group" QR codes in a chat screen's OCR text, by rule, without a model.

Someone posting a group QR code is worth a note on the admin page: a person can go
back to ChatApp, find the code and join. The code itself is never uploaded; the
record says which group, who, when, and which screenshot on this Mac it is in.

Why a rule and not the extractor: the QR card's printed text is fixed
("该二维码7天内(12月8日前)有效，重新进入将更新", "邀请你加入群聊…"), the local
model only reads OCR text and is weak on intent, and a screen with nothing but a
QR code has no item words, so the prefilter would drop it before any model saw it.
This runs on every screenshot before the prefilter.

The sender is a guess from position: the OCR text has no sizes, so the nearest
short line above the card that is not a time divider or card text is taken as
the name. The record says so in its notes.

Bump QR_RULE_VERSION when the markers or the sender guess change.
"""

import re
from datetime import datetime

from harvestradar.collector.timeparse import parse_divider

QR_RULE_VERSION = "v2"  # v2 (2026-12-05): the card's header "群聊：…" counts on its own

# Text printed on the QR card or the invitation card, Chinese and English ChatApp.
MARKERS = re.compile(
    r"该二维码.{0,20}有效"
    r"|二维码.{0,10}加入群聊"
    r"|邀请你加入群聊"
    r"|this qr code .{0,40}(valid|expire)"
    r"|invited you to join (the )?group chat",
    re.I,
)
# The QR card's header, the group's name after "群聊：". 2026-12-05 a real card was missed: its
# small print ("该二维码7天内(12月11日前)有效…") is tiny grey text under the code, and that was all v1 looked for.
HEADER = re.compile(r"^\s*(群聊|group chat)\s*[:：]", re.I)
CARD_SPAN = 8  # lines from the header down to the small print; the code itself can leave a few noise lines
# Card lines that are not the sender: the group name on the card, the marker, "scan to join".
CARD_LINE = re.compile(r"群聊|二维码|扫一扫|group chat|qr code|scan", re.I)
NAME_MAX = 20  # a ChatApp name line (names and group nicknames are at most 16); longer lines are messages
NO_SENDER = "（没认出发言人）"


def _divider(line: str, now: datetime) -> bool:
    try:
        return parse_divider(line.strip(), now) is not None
    except ValueError:
        return False


def group_qr_leads(ocr_text: str, captured_at: str | None = None) -> list[dict]:
    """One lead per QR / invitation card on the screen, same fields as the extractor's leads."""
    lines = [l.strip() for l in (ocr_text or "").splitlines()]
    try:
        now = datetime.fromisoformat(captured_at) if captured_at else datetime.now()
    except ValueError:
        now = datetime.now()
    leads, used = [], set()
    for i, line in enumerate(lines):
        if i in used:
            continue
        if HEADER.match(line):
            # The card's own header "群聊：<group>": big enough to read even when the small print at the
            # bottom is not. Down to that small print is one card; between them sit the QR code's OCR
            # noise and lines like "snowfox.life", which are not the sender.
            start = end = i
            for j in range(i + 1, min(len(lines), i + 1 + CARD_SPAN)):
                if MARKERS.search(lines[j]):
                    end = j
                    break
            quote = line  # the header alone: the same card read with or without its small print is one record
        elif MARKERS.search(line):
            # the small print (or an invitation card) with no header read above it
            start = end = i
            while start > 0 and lines[start - 1] and CARD_LINE.search(lines[start - 1]) and not _divider(lines[start - 1], now):
                start -= 1
            quote = " ".join(l for l in lines[start:i + 1] if l)
        else:
            continue
        used.update(range(start, end + 1))
        sender, sent_at, first = NO_SENDER, "", True
        for j in range(start - 1, -1, -1):
            above = lines[j]
            if not above:
                continue
            if _divider(above, now):
                sent_at = above  # the nearest divider above is when this was sent
                break
            # ChatApp puts the name right above the image; a long line there is someone's
            # message (the name was not read), and an older short line would be the wrong person
            if first and len(above) <= NAME_MAX:
                sender = above
            first = False
        leads.append({
            "sender": sender,
            "kind": "group_qr",
            "item_type": "unknown",
            "location": "",
            "dates": [],
            "male": 0,
            "female": 0,
            "quote": quote,
            "sent_at": sent_at,
            "notes": "加群二维码：码没上传，回聊天软件里按群和时间找；发言人是按 OCR 位置猜的，核对一下",
        })
    return leads
