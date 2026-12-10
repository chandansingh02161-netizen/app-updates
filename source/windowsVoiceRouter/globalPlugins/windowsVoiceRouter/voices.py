# Windows Voice Router: the voices the current synthesizer offers.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Reading what the current synthesizer can do, without changing any of it."""

import logHandler

log = logHandler.log


def currentSynth():
	try:
		import synthDriverHandler

		return synthDriverHandler.getSynth()
	except Exception:
		log.debugWarning("Windows Voice Router: could not get the synthesizer", exc_info=True)
		return None


def primaryLanguage(language):
	if not language:
		return None
	tag = str(language).replace("-", "_").split("_")[0].strip().lower()
	return tag or None


def voiceLanguage(synth=None):
	"""The language of the voice NVDA is using now."""
	synth = synth or currentSynth()
	if synth is None:
		return None
	try:
		return synth.availableVoices[synth.voice].language
	except Exception:
		return None


#: The last answer, so the voice list is not rebuilt for every spoken phrase.
_cache = {"key": None, "value": None}


def defaultLanguage():
	"""The language text is read in when nothing says otherwise."""
	synth = currentSynth()
	key = None
	if synth is not None:
		try:
			key = (id(synth), getattr(synth, "voice", None))
		except Exception:
			key = None
	if key is not None and _cache["key"] == key:
		return _cache["value"]
	language = voiceLanguage(synth)
	if language is None:
		try:
			import languageHandler

			language = languageHandler.getLanguage()
		except Exception:
			log.debugWarning("Windows Voice Router: could not get NVDA's language", exc_info=True)
			language = None
	if key is not None:
		_cache["key"] = key
		_cache["value"] = language
	return language


def voicesForLanguage(language, synth=None):
	"""The names of the voices this synthesizer has for a language."""
	primary = primaryLanguage(language)
	if primary is None:
		return []
	synth = synth or currentSynth()
	if synth is None:
		return []
	try:
		available = synth.availableVoices
	except Exception:
		return []
	names = []
	for voice in available.values():
		if primaryLanguage(getattr(voice, "language", None)) != primary:
			continue
		name = getattr(voice, "displayName", None) or getattr(voice, "name", None)
		if name:
			names.append(name)
	return names


def supportsLanguage(language, synth=None):
	"""Whether the synthesizer can read a language at all."""
	synth = synth or currentSynth()
	if synth is None:
		return False
	try:
		return bool(synth.languageIsSupported(language))
	except Exception:
		return bool(voicesForLanguage(language, synth))
