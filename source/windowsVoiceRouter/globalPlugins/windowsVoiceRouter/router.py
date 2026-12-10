# Windows Voice Router: adding the language to the speech NVDA is about to make.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""The speech filter.

NVDA hands a sequence of text and commands to the synthesizer. Apps that say
which language their text is in already put a language command in that
sequence, and NVDA switches voice on it. This module adds the same command for
text that says nothing, which is most of the text on a Windows machine, and
puts the language back afterwards so the next thing NVDA says is not affected.

Nothing is ever added to what is spoken: only language commands go in, and a
failure here returns the sequence untouched, so speech can never be lost.
"""

from speech.commands import CharacterModeCommand, LangChangeCommand

from . import detector

#: A run with fewer letters than this keeps the language it is already in.
#: Typing one Hindi character at a time, or a stray single letter inside a
#: sentence, must not make the voice jump; a missed switch is cheaper than a
#: wrong one.
MIN_RUN_LETTERS = 2


def _effective(language, fallback):
	primary = detector.primaryLanguage(language)
	if primary:
		return primary
	return detector.primaryLanguage(fallback)


def _targetLanguage(script, current, currentFromTag):
	"""The language this run should be read in, or None to leave it as it is."""
	detected = detector.languageForScript(script)
	if detected is None:
		return None
	if currentFromTag:
		tagScript = detector.LANGUAGE_SCRIPTS.get(current)
		if tagScript is None or tagScript == script:
			# The tag fits the text, or we cannot tell: the tag keeps it.
			return None
		return detected
	if detected == current:
		return None
	return detected


def routeText(text, current, currentFromTag, fastMode=False, minLetters=1):
	"""Route one piece of text. Returns a list of text and language commands."""
	if not text:
		return [text]
	if fastMode and detector.letterCount(text) < max(1, int(minLetters)):
		return [text]
	result = []
	for runText, script in detector.splitRuns(text):
		target = _targetLanguage(script, current, currentFromTag) if script else None
		if target is not None and detector.letterCount(runText) < MIN_RUN_LETTERS:
			target = None
		if target is None:
			result.append(runText)
			continue
		result.append(LangChangeCommand(target))
		result.append(runText)
		current = target
		currentFromTag = True
	return result


def route(sequence, baseline=None, enabled=True, fastMode=False, minLetters=1):
	"""Route a whole speech sequence.

	baseline is the language the synthesizer would use if nothing said
	otherwise: the language of the chosen voice, or NVDA's own language.
	"""
	if not enabled or not sequence:
		return sequence
	startLanguage = None
	first = sequence[0]
	if isinstance(first, LangChangeCommand):
		startLanguage = first.lang
	startPrimary = _effective(startLanguage, baseline) or "en"
	current = startPrimary
	currentFromTag = startLanguage is not None
	out = []
	changed = False
	characterMode = False
	for item in sequence:
		if isinstance(item, CharacterModeCommand):
			characterMode = bool(item.state)
			out.append(item)
			continue
		if isinstance(item, LangChangeCommand):
			current = _effective(item.lang, baseline) or current
			currentFromTag = True
			out.append(item)
			continue
		if not isinstance(item, str) or not item:
			out.append(item)
			continue
		if characterMode:
			# Text being spelt or echoed one character at a time. Switching the
			# voice for every keystroke would cost more than it gives, so it is
			# left in the voice NVDA already has.
			out.append(item)
			continue
		for produced in routeText(item, current, currentFromTag, fastMode, minLetters):
			if isinstance(produced, LangChangeCommand):
				changed = True
				current = _effective(produced.lang, baseline) or current
				currentFromTag = True
			out.append(produced)
	if changed and current != startPrimary:
		# Put the language back, so the next thing NVDA says is unchanged.
		out.append(LangChangeCommand(startLanguage))
	return out
