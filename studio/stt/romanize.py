"""Revised Romanization with pronunciation adjustments for common sound changes."""

import re

from korean_romanizer.romanizer import Romanizer

SYLLABLES = re.compile(r"[가-힣]+")


def _pronounce(word):
    syllables = []
    for char in word:
        onset, rest = divmod(ord(char) - 0xAC00, 588)
        medial, final = divmod(rest, 28)
        syllables.append([onset, medial, final])
    for previous, current in zip(syllables, syllables[1:]):
        final, onset, vowel = previous[2], current[0], current[1]
        # ㄷ/ㅌ before 이 become ㅈ/ㅊ.
        if onset == 11 and vowel == 20 and final in (7, 25):
            previous[2], current[0] = 0, (12 if final == 7 else 14)
        # ㄴ and ㄹ together become a double lateral.
        elif (final, onset) in ((4, 5), (8, 2)):
            previous[2], current[0] = 8, 5
        elif final == 8 and onset == 11 and vowel in (2, 6, 12, 17, 20):
            current[0] = 5
        # Nasal assimilation before ㄴ/ㅁ and before ㄹ after a nasal or stop.
        elif onset in (2, 6, 5):
            if onset == 5 and final in (1, 7, 16, 17, 21):
                current[0] = 2
            if current[0] in (2, 6):
                previous[2] = {1: 21, 7: 4, 17: 16}.get(final, final)
    return "".join(chr(0xAC00 + onset * 588 + medial * 28 + final)
                   for onset, medial, final in syllables)


def romanize_text(text):
    return SYLLABLES.sub(lambda match: Romanizer(_pronounce(match.group())).romanize(), text)
