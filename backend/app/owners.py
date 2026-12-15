"""Rule-based owner identification (proposal Table 4; annotation guideline §3).

A transparent, non-LLM baseline for Gantt row 10. Given a decision's evidence
utterances and the turns that follow, apply the owner rules in order:

1. Named in third person   "Hamza will do the testing."      -> Hamza
2. First-person commitment "I'll handle it." / "Leave it with me." -> the speaker
3. Request then acceptance "Ahmed, can you lead it?" - "Sure." -> who accepts
4. Otherwise (collective or vague: "we'll", "someone")       -> None (Unassigned)

Names are only taken from the people known to the meeting (speaker names,
project members or AMI roles), so the rules never invent an owner.
"""
import re

FIRST_PERSON = re.compile(
    r"\b(i'll|i will|i can|i'm going to|i am going to|let me|leave it with me|i'll take|i'll do|"
    r"i'll handle|i'll own|i'll lead|i'll look into|i'll check|i'll send|i'll draft|i'll set up|"
    r"i'll get|i'll make|i'll write|i'll prepare|i'll sort|i'll talk|i'll ask|i'll update|i'll fix|"
    r"i'll test|i'll finish|that's on me|on it|i take|i'll take care)\b", re.IGNORECASE)
REQUEST = re.compile(r"\b(can you|could you|would you|will you|are you able to|can i ask you to|"
                     r"please|you take|you handle|you own|you lead|you do)\b", re.IGNORECASE)
ACCEPT = re.compile(r"^\W*(sure|ok|okay|yes|yeah|yep|fine|will do|no problem|of course|alright|"
                    r"all right|i can|i'll|happy to|definitely|absolutely|sounds good)\b", re.IGNORECASE)
VAGUE = re.compile(r"\b(someone|somebody|anyone|we'll|we will|we should|we need|let's|let us)\b", re.IGNORECASE)
FUTURE = r"(?:will|'ll|is going to|is gonna|can|should|has to|needs to|is taking|takes|owns|is doing|is handling)"


def _alias_pattern(alias):
    return re.escape(alias).replace(r"\ ", r"\s+")


def owner_for(evidence, following=(), people=(), aliases=None, lookahead=3):
    """Return the owner name (or None) for one decision.

    ``evidence`` and ``following`` are utterances with ``speaker`` and ``text``;
    ``people`` are the names that may own work; ``aliases`` maps an extra
    spelling ("the industrial designer") to one of those names.
    """
    names = {name: name for name in people if name}
    names.update({alias: name for alias, name in (aliases or {}).items() if name})

    turns = list(evidence) + list(following[:lookahead])

    # 1a. A named person is addressed ("Hina, that's yours", "Danish, set it up")
    # and that person accepts in a later turn: request followed by acceptance.
    for index, utterance in enumerate(evidence):
        for alias, name in sorted(names.items(), key=lambda item: -len(item[0])):
            if name == utterance["speaker"] or not re.search(rf"\b{_alias_pattern(alias)}\b", utterance["text"], re.IGNORECASE):
                continue
            if any(reply["speaker"] == name and (ACCEPT.search(reply["text"]) or FIRST_PERSON.search(reply["text"]))
                   for reply in turns[index + 1:index + 1 + lookahead]):
                return name

    # 1b. Third person: "<Name> will ...", or "<Name>, you take ..." in the evidence.
    for utterance in evidence:
        text = utterance["text"]
        for alias, name in sorted(names.items(), key=lambda item: -len(item[0])):
            pattern = _alias_pattern(alias)
            if re.search(rf"\b{pattern}\s+{FUTURE}\b", text, re.IGNORECASE) and name != utterance["speaker"]:
                return name
            if re.search(rf"\b{pattern}\b", text, re.IGNORECASE) and REQUEST.search(text):
                # 3. Request addressed to a named person: owner if they accept.
                for reply in following[:lookahead]:
                    if reply["speaker"] == name and ACCEPT.search(reply["text"]):
                        return name
                return name if re.search(rf"\b{pattern}\b\s*,?\s*(you|can you|could you)", text, re.IGNORECASE) else None

    # 2. First-person commitment by the speaker.
    for utterance in evidence:
        if FIRST_PERSON.search(utterance["text"]) and utterance["speaker"] in names.values():
            return utterance["speaker"]

    # 3. Unnamed request ("Can you take that?") accepted by the next different speaker.
    for utterance in evidence:
        if REQUEST.search(utterance["text"]) and not VAGUE.search(utterance["text"]):
            for reply in following[:lookahead]:
                if reply["speaker"] != utterance["speaker"] and ACCEPT.search(reply["text"]):
                    return reply["speaker"] if reply["speaker"] in names.values() else None
    # A first-person acceptance in the turns right after the decision.
    for reply in following[:1]:
        if FIRST_PERSON.search(reply["text"]) and reply["speaker"] in names.values():
            return reply["speaker"]
    return None
