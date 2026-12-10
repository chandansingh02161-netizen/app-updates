# Windows Voice Router: which language is this text written in.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Working out the language of text that does not say which language it is.

Hindi and English are written in different scripts, so a letter count settles
the question without a language model, without a file and without a network
request. The same is true of the other scripts listed here, but only
Devanagari and Latin are switched between in this version: a wrong switch is
worse than a missed one.
"""

import unicodedata

#: Script ranges, checked in order. Ranges must not overlap.
SCRIPT_RANGES = (
	(0x0041, 0x005A, "Latin"),
	(0x0061, 0x007A, "Latin"),
	(0x00C0, 0x024F, "Latin"),
	(0x1E00, 0x1EFF, "Latin"),
	(0x0370, 0x03FF, "Greek"),
	(0x0400, 0x04FF, "Cyrillic"),
	(0x0590, 0x05FF, "Hebrew"),
	(0x0600, 0x06FF, "Arabic"),
	(0x0750, 0x077F, "Arabic"),
	(0x0900, 0x097F, "Devanagari"),
	(0x0980, 0x09FF, "Bengali"),
	(0x0A00, 0x0A7F, "Gurmukhi"),
	(0x0A80, 0x0AFF, "Gujarati"),
	(0x0B00, 0x0B7F, "Oriya"),
	(0x0B80, 0x0BFF, "Tamil"),
	(0x0C00, 0x0C7F, "Telugu"),
	(0x0C80, 0x0CFF, "Kannada"),
	(0x0D00, 0x0D7F, "Malayalam"),
	(0x0D80, 0x0DFF, "Sinhala"),
	(0x0E00, 0x0E7F, "Thai"),
	(0x3040, 0x309F, "Hiragana"),
	(0x30A0, 0x30FF, "Katakana"),
	(0x4E00, 0x9FFF, "Han"),
	(0xAC00, 0xD7AF, "Hangul"),
)

#: The language each script is read in, when it is a script this version
#: switches for.
SCRIPT_LANGUAGES = {
	"Latin": "en",
	"Devanagari": "hi",
}

#: The scripts this version switches between.
ENABLED_SCRIPTS = ("Latin", "Devanagari")

#: The script each language is normally written in, for the rule that a tag
#: cannot keep text it plainly does not match. Languages not listed here are
#: left alone: we cannot tell, so the tag wins.
LANGUAGE_SCRIPTS = {
	"en": "Latin",
	"hi": "Devanagari",
	"mr": "Devanagari",
	"ne": "Devanagari",
	"sa": "Devanagari",
	"bn": "Bengali",
	"as": "Bengali",
	"pa": "Gurmukhi",
	"gu": "Gujarati",
	"or": "Oriya",
	"ta": "Tamil",
	"te": "Telugu",
	"kn": "Kannada",
	"ml": "Malayalam",
	"si": "Sinhala",
	"th": "Thai",
	"ru": "Cyrillic",
	"uk": "Cyrillic",
	"bg": "Cyrillic",
	"sr": "Cyrillic",
	"el": "Greek",
	"he": "Hebrew",
	"ar": "Arabic",
	"fa": "Arabic",
	"ur": "Arabic",
	"ja": "Hiragana",
	"ko": "Hangul",
	"zh": "Han",
}


def isLetter(character):
	return unicodedata.category(character).startswith("L")


def primaryLanguage(language):
	"""Reduce a language tag to the part that names the language.

	en_US, en-US and en all become en, so a tag and a detected language can be
	compared without a false difference.
	"""
	if not language:
		return None
	tag = str(language).replace("-", "_").split("_")[0].strip().lower()
	return tag or None


def scriptOf(character):
	"""The script of one character, or None when it is not a letter."""
	if not isLetter(character):
		return None
	code = ord(character)
	for low, high, name in SCRIPT_RANGES:
		if low <= code <= high:
			return name
	return None


def letterCount(text):
	return sum(1 for character in text if isLetter(character))


def countScripts(text):
	"""How many letters of each script the text contains."""
	counts = {}
	for character in text:
		script = scriptOf(character)
		if script is not None:
			counts[script] = counts.get(script, 0) + 1
	return counts


def dominantScript(text):
	"""The script most of the text's letters are written in, or None."""
	counts = countScripts(text)
	if not counts:
		return None
	best = max(counts.items(), key=lambda item: item[1])
	return best[0]


def languageForScript(script):
	"""The language to switch to for a script, or None to leave it alone."""
	if script in ENABLED_SCRIPTS:
		return SCRIPT_LANGUAGES.get(script)
	return None


def tagContradictsText(language, text):
	"""Whether a language tag plainly does not match the text under it.

	A tag is trusted unless its script and the text's script are different,
	which happens when an app keeps one language on text it did not translate.
	The other script has to be clearly the larger one before we overrule a tag.
	"""
	tagScript = LANGUAGE_SCRIPTS.get(primaryLanguage(language))
	if tagScript is None:
		return False
	counts = countScripts(text)
	dominant = dominantScript(text)
	if dominant is None or dominant == tagScript:
		return False
	return counts.get(dominant, 0) >= max(2, counts.get(tagScript, 0) * 2)


def splitRuns(text):
	"""Split text into (text, script) runs, one run per script.

	Characters that are not letters stay with the run they follow, so the
	spaces, digits and punctuation of a sentence are never spoken twice or
	dropped.
	"""
	runs = []
	buffer = []
	bufferScript = None
	for character in text:
		script = scriptOf(character)
		if script is None:
			buffer.append(character)
			continue
		if bufferScript is None:
			bufferScript = script
			buffer.append(character)
			continue
		if script != bufferScript:
			runs.append(("".join(buffer), bufferScript))
			buffer = [character]
			bufferScript = script
			continue
		buffer.append(character)
	if buffer:
		runs.append(("".join(buffer), bufferScript))
	merged = []
	for runText, runScript in runs:
		if merged and (runScript is None or runScript == merged[-1][1]):
			merged[-1] = (merged[-1][0] + runText, merged[-1][1])
			continue
		merged.append((runText, runScript))
	return merged
