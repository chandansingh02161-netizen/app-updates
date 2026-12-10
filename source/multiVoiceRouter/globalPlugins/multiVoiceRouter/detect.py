# Multi Voice Router: working out the language of text from its letters.
# A part of the Multi Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Which language a piece of text is written in, from the script of its letters.

Hindi is written in Devanagari and English in Latin letters, and the two cannot
be confused, so no model, no dictionary and no statistics are needed: a table of
character ranges answers it. That is why this file is short and why it cannot
drift as a downloaded model would.

Two rules keep it quiet, because a wrong switch is worse than a missed one:

* a run of Latin letters inside Devanagari text stays Hindi unless it is a real
  word, so a name or a file name is not read in the English voice;
* with word boundaries on, a change of script inside a word never switches, so
  a half-typed word does not flip the voice in the middle.
"""

HINDI = "hi"
ENGLISH = "en"

#: Devanagari, Devanagari Extended and the Vedic extensions.
DEVANAGARI = ((0x0900, 0x097F), (0xA8E0, 0xA8FF), (0x1CD0, 0x1CFF))

#: Latin, Latin-1 Supplement letters, Latin Extended-A and B, Latin Extended Additional.
LATIN = ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F), (0x1E00, 0x1EFF))

#: What a language is called in NVDA's own language commands.
LANGUAGE_TAGS = {HINDI: "hi", ENGLISH: "en"}


def inRanges(code, ranges):
	for start, end in ranges:
		if start <= code <= end:
			return True
	return False


def scriptOf(character):
	"""hi, en, or None for anything that is not a letter of either script."""
	if not character:
		return None
	code = ord(character)
	if inRanges(code, DEVANAGARI):
		return HINDI
	if inRanges(code, LATIN):
		return ENGLISH
	return None


def scriptRuns(text):
	"""Split text into (script, text) runs. Digits and punctuation join the run before them."""
	runs = []
	for character in text:
		script = scriptOf(character)
		if script is None:
			if runs:
				runs[-1][1].append(character)
			else:
				runs.append([None, [character]])
			continue
		if runs and runs[-1][0] == script:
			runs[-1][1].append(character)
		else:
			runs.append([script, [character]])
	# Anything before the first letter belongs to the first real run.
	leading = []
	while runs and runs[0][0] is None:
		leading.extend(runs.pop(0)[1])
	if leading and runs:
		runs[0][1][0:0] = leading
	elif leading:
		runs.append([None, leading])
	return [(script, "".join(chars)) for script, chars in runs]


def lettersIn(text):
	"""How many letters, as opposed to digits, spaces and punctuation."""
	return sum(1 for character in text if scriptOf(character) is not None)


def _insideWord(text, position):
	"""Whether a boundary at position falls inside a word.

	A word here is a run of letters with no space or punctuation between them, in
	either script, so "हिन्दीtext" has one boundary and it is inside the word.
	"""
	if position <= 0 or position >= len(text):
		return False
	return scriptOf(text[position - 1]) is not None and scriptOf(text[position]) is not None


class Options:
	"""The rules, taken from the add-on's settings."""

	def __init__(self, wordBoundary=True, minDevanagari=1, minLatinLetters=4, numbers="surrounding"):
		self.wordBoundary = bool(wordBoundary)
		self.minDevanagari = max(1, int(minDevanagari or 1))
		self.minLatinLetters = max(1, int(minLatinLetters or 4))
		self.numbers = numbers if numbers in (HINDI, ENGLISH) else "surrounding"


def languageRuns(text, options=None):
	"""[(language, text)] for one string, with the rules applied."""
	options = options or Options()
	runs = scriptRuns(text)
	if not runs:
		return []
	resolved = []
	for script, piece in runs:
		if script is None:
			# Only text with no letters at all can arrive here.
			resolved.append([None, piece])
			continue
		resolved.append([script, piece])
	# A short Latin run between Devanagari runs is a name or a code, not English.
	if len(resolved) > 1:
		merged = []
		for index, (script, piece) in enumerate(resolved):
			previous = merged[-1] if merged else None
			following = resolved[index + 1] if index + 1 < len(resolved) else None
			if (
				script == ENGLISH
				and previous is not None
				and previous[0] == HINDI
				and following is not None
				and following[0] == HINDI
				and lettersIn(piece) < options.minLatinLetters
			):
				previous[1] += piece
				continue
			if script == HINDI and lettersIn(piece) < options.minDevanagari:
				if previous is not None:
					previous[1] += piece
					continue
			merged.append([script, piece])
		resolved = merged
	# A switch inside a word waits for the word to end.
	if options.wordBoundary and len(resolved) > 1:
		merged = []
		consumed = 0
		for script, piece in resolved:
			if merged and _insideWord(text, consumed):
				merged[-1][1] += piece
			else:
				merged.append([script, piece])
			consumed += len(piece)
		resolved = merged
	# Digits and punctuation follow the text around them unless told otherwise.
	out = []
	for script, piece in resolved:
		language = script or (out[-1][0] if out else None)
		if language is None:
			language = ENGLISH
		out.append([language, piece])
	if options.numbers in (HINDI, ENGLISH):
		out = _numbersIn(out, options.numbers)
	coalesced = []
	for language, piece in out:
		if not piece:
			continue
		if coalesced and coalesced[-1][0] == language:
			coalesced[-1][1] += piece
		else:
			coalesced.append([language, piece])
	return [(language, piece) for language, piece in coalesced]


def _numbersIn(runs, language):
	"""Read the digits of every run in one language, splitting the run if needed."""
	import re

	result = []
	for runLanguage, piece in runs:
		parts = re.split(r"(\d[\d.,]*)", piece)
		for index, part in enumerate(parts):
			if not part:
				continue
			target = language if index % 2 else runLanguage
			if result and result[-1][0] == target:
				result[-1][1] += part
			else:
				result.append([target, part])
	return result


def insertLanguageChanges(speechSequence, options=None, languageTag=None, initial=None):
	"""Put one language command before each change of language in a speech sequence.

	Everything that is not a string is left exactly where it was, so an index, a
	break or a rate command keeps its place. A sequence with nothing to change is
	returned as it came.
	"""
	languageTag = languageTag or (lambda language: LANGUAGE_TAGS.get(language, language))
	result = []
	current = initial
	changed = False
	for item in speechSequence or ():
		if isinstance(item, _languageCommandType()):
			# NVDA's own language command, from its Automatic language
			# switching. It is kept where it is, and it counts as the language
			# in force, so the next run does not repeat it.
			result.append(item)
			current = languageForTag(getattr(item, "lang", None)) or current
			continue
		if not isinstance(item, str):
			result.append(item)
			continue
		if not item:
			result.append(item)
			continue
		for language, piece in languageRuns(item, options):
			if language != current:
				result.append(_languageCommand(languageTag(language)))
				current = language
				changed = True
			result.append(piece)
	if not changed:
		return speechSequence
	return result


def _languageCommand(tag):
	from speech.commands import LangChangeCommand

	return LangChangeCommand(tag)


def _languageCommandType():
	from speech.commands import LangChangeCommand

	return LangChangeCommand


def languageForTag(tag):
	"""The language of a command tag: en_US, en-US and en all mean English."""
	if not tag:
		return None
	primary = str(tag).replace("-", "_").split("_")[0].strip().lower()
	for language, known in LANGUAGE_TAGS.items():
		if primary == known:
			return language
	return None
