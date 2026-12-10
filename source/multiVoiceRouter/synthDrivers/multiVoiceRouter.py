# Multi Voice Router: one synthesizer that hosts a different synthesizer per language.
# A part of the Multi Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""A synthesizer driver that owns no voice of its own.

It reads the language of each piece of speech NVDA is about to make, and hands
that piece to whichever installed synthesizer is chosen for that language. So
English can come from Eloquence and Hindi from Vocalizer, which no single
synthesizer can do, at the cost of a real pause at each change: the other
synthesizer has to be started.

Safety rules, in order of importance:

* speech is never lost, and NVDA is never left waiting. Every piece handed to a
  synthesizer reports its index and its end; a piece no synthesizer could take
  reports them itself; a chosen synthesizer that cannot start is replaced by
  eSpeak for that piece; and a failure inside this driver leaves NVDA speaking
  with whatever it had;
* nothing here changes another synthesizer's saved settings: the chosen one is
  started, given this driver's rate, pitch and volume for the moment, and kept
  until the synthesizer is changed or NVDA closes;
* every entry point is wrapped, so a broken synthesizer cannot take NVDA down.
"""

import collections

import addonHandler

addonHandler.initTranslation()

import config
import logHandler
import synthDriverHandler
from speech.commands import IndexCommand, LangChangeCommand
from synthDriverHandler import SynthDriver as SynthDriverBase
from synthDriverHandler import VoiceInfo, synthDoneSpeaking, synthIndexReached

log = logHandler.log

#: The name of this driver, which is also its module name and its config key.
DRIVER_NAME = "multiVoiceRouter"

#: Our own settings section.
SECTION = "multiVoiceRouter"

#: The languages this version separates. Hindi and English are told apart by
#: their letters, which is what the router add-on already does.
LANGUAGES = ("hi", "en")

#: The synthesizer NVDA always has, used when a chosen one cannot start.
FALLBACK_SYNTH = "espeak"

#: -1 in a per-language rate, pitch or volume means "use NVDA's own value".
FOLLOW_NVDA = -1

CONFIG_SPEC = {
	"defaultLanguage": "string(default=\"en\")",
	"voice_hi": "string(default=\"\")",
	"voice_en": "string(default=\"\")",
	"rate": "integer(default=50,min=0,max=100)",
	"pitch": "integer(default=50,min=0,max=100)",
	"volume": "integer(default=100,min=0,max=100)",
	"rate_hi": "integer(default=-1,min=-1,max=100)",
	"pitch_hi": "integer(default=-1,min=-1,max=100)",
	"volume_hi": "integer(default=-1,min=-1,max=100)",
	"rate_en": "integer(default=-1,min=-1,max=100)",
	"pitch_en": "integer(default=-1,min=-1,max=100)",
	"volume_en": "integer(default=-1,min=-1,max=100)",
	"punctuation_hi": "string(default=\"\")",
	"punctuation_en": "string(default=\"\")",
	"routing": "boolean(default=True)",
	"wordBoundary": "boolean(default=True)",
	"minDevanagari": "integer(default=1,min=1,max=10)",
	"minLatinLetters": "integer(default=4,min=1,max=10)",
	"numbers": "option('surrounding', 'hi', 'en', default='surrounding')",
	# The date of the last automatic update check, and a version already
	# announced, so the same notice is not repeated at every start.
	"lastUpdateCheck": "string(default=\"\")",
	"notifiedVersion": "string(default=\"\")",
	"warnedUnset": "boolean(default=False)",
	"warnedNoLanguageSwitching": "boolean(default=False)",
}


def registerConfig():
	"""Make our settings known to NVDA. Safe to call more than once."""
	try:
		if SECTION not in config.conf.spec:
			config.conf.spec[SECTION] = dict(CONFIG_SPEC)
	except Exception:
		log.error("Multi Voice Router: could not register its settings", exc_info=True)


def confValue(key, default=None):
	try:
		return config.conf[SECTION][key]
	except Exception:
		return default


def setConfValue(key, value):
	try:
		config.conf[SECTION][key] = value
	except Exception:
		log.error("Multi Voice Router: could not save %s" % key, exc_info=True)


def primaryLanguage(tag):
	"""en_US, en-US and en all become en; anything else gives None."""
	if not tag:
		return None
	text = str(tag).replace("-", "_").split("_")[0].strip().lower()
	return text or None


def languageKey(tag):
	"""The language this driver can route for a tag, or None."""
	primary = primaryLanguage(tag)
	if primary in LANGUAGES:
		return primary
	return None


def parseChoice(value):
	"""A saved choice is "synthesizer" or "synthesizer|voice"."""
	text = str(value or "").strip()
	if not text:
		return None, None
	if "|" in text:
		name, voice = text.split("|", 1)
		return name.strip() or None, voice.strip() or None
	return text, None


def choiceFor(language):
	"""The (synthesizer, voice) chosen for a language, either of which may be None."""
	return parseChoice(confValue("voice_%s" % language, ""))


def stopSavingItsSettings(driver):
	"""Stop a started synthesizer writing its settings when NVDA saves them.

	A synthesizer registers such a save when it is created, and this driver only
	gives it values for the moment, so that save must not happen: it would put
	this driver's rate, pitch, volume and voice into the other synthesizer's own
	settings, where they would outlive the router.
	"""
	try:
		unregister = getattr(driver, "_unregisterConfigSaveAction", None)
		if unregister is not None:
			unregister()
	except Exception:
		log.debugWarning("Multi Voice Router: could not stop a synthesizer saving its settings", exc_info=True)


def synthEntries():
	"""Every synthesizer installed on this machine, as (name, description).

	Nothing is started: the list comes from NVDA's own list of installed
	synthesizers, which is the only way to fill the settings page without
	paying for every synthesizer's start and stop.
	"""
	entries = []
	try:
		synthList = synthDriverHandler.getSynthList()
	except Exception:
		log.error("Multi Voice Router: could not list the synthesizers", exc_info=True)
		return entries
	for name, description in synthList:
		if name in (DRIVER_NAME, "silence"):
			continue
		entries.append((name, description))
	return entries


def voiceEntries(name):
	"""The voices of one synthesizer, as (voiceId, label), or nothing.

	This starts that one synthesizer and closes it again. It is only called for
	the synthesizer the user is looking at, never for the whole list.
	"""
	if not name or name in (DRIVER_NAME, "silence"):
		return []
	driver = None
	try:
		driver = synthDriverHandler.getSynthInstance(name)
		stopSavingItsSettings(driver)
		voices = list(driver.availableVoices.values())
	except Exception:
		log.debugWarning("Multi Voice Router: could not open %s to list its voices" % name, exc_info=True)
		return []
	finally:
		if driver is not None:
			try:
				driver.terminate()
			except Exception:
				log.debugWarning("Multi Voice Router: could not close %s again" % name, exc_info=True)
	return [(voice.id, getattr(voice, "displayName", None) or voice.id) for voice in voices]


def hasText(items):
	"""Whether a piece of speech has anything to say."""
	return any(isinstance(item, str) and item for item in items)


class SynthDriver(SynthDriverBase):
	"""The synthesizer NVDA sees: it speaks through the chosen synthesizers."""

	name = DRIVER_NAME
	description = _("Multi Voice Router (a different synthesizer per language)")

	supportedSettings = [  # noqa: RUF012
		SynthDriverBase.VoiceSetting(),
		SynthDriverBase.RateSetting(),
		SynthDriverBase.PitchSetting(),
		SynthDriverBase.VolumeSetting(),
	]

	# What this driver itself handles: the language, which decides the
	# synthesizer, and the index, which it passes on from the one that speaks.
	# Anything else is offered to the synthesizer behind it, and dropped when
	# that one cannot use it.
	supportedCommands = frozenset({IndexCommand, LangChangeCommand})  # noqa: RUF012

	supportedNotifications = frozenset({synthIndexReached, synthDoneSpeaking})  # noqa: RUF012

	@classmethod
	def check(cls):
		# Always usable: it speaks through whatever is installed, and falls back
		# to eSpeak when nothing else will start.
		return True

	def __init__(self):
		super().__init__()
		registerConfig()
		self._drivers = {}
		# Which synthesizers owe NVDA the end of a piece, and for which utterance.
		self._awaiting = {}
		self._failed = set()
		self._generation = 0
		language = languageKey(confValue("defaultLanguage", "en")) or "en"
		self._voice = language
		try:
			synthIndexReached.register(self._onIndexReached)
			synthDoneSpeaking.register(self._onDoneSpeaking)
		except Exception:
			log.error("Multi Voice Router: could not listen to its synthesizers", exc_info=True)

	def terminate(self):
		self._generation += 1
		self._awaiting = {}
		for handler, action in (
			(self._onIndexReached, synthIndexReached),
			(self._onDoneSpeaking, synthDoneSpeaking),
		):
			try:
				action.unregister(handler)
			except Exception:
				log.debugWarning("Multi Voice Router: could not stop listening", exc_info=True)
		for name, driver in list(self._drivers.items()):
			if driver is None:
				continue
			try:
				driver.terminate()
			except Exception:
				log.debugWarning("Multi Voice Router: could not close %s" % name, exc_info=True)
		self._drivers = {}
		try:
			super().terminate()
		except Exception:
			pass

	# The synthesizers behind this one.

	def _resolvedName(self, name):
		"""The synthesizer a saved choice really means."""
		name = name or FALLBACK_SYNTH
		if name == DRIVER_NAME:
			# A hand-edited setting can point at this driver itself, which would
			# be this driver speaking through itself.
			log.error("Multi Voice Router: a choice points at the router itself; using %s" % FALLBACK_SYNTH)
			return FALLBACK_SYNTH
		return name

	def _driver(self, name):
		"""The named synthesizer, started on first use, or None."""
		name = self._resolvedName(name)
		if name in self._drivers:
			return self._drivers[name]
		driver = None
		if name not in self._failed:
			try:
				driver = synthDriverHandler.getSynthInstance(name)
				stopSavingItsSettings(driver)
			except Exception:
				log.error("Multi Voice Router: the %s synthesizer did not start" % name, exc_info=True)
				self._failed.add(name)
				driver = None
		self._drivers[name] = driver
		return driver

	def _nameOf(self, synth):
		"""Which of the started synthesizers this is, or None."""
		if synth is None or synth is self:
			return None
		for name, driver in self._drivers.items():
			if driver is synth:
				return name
		return None

	def _chooseVoice(self, driver, voice):
		try:
			if voice in driver.availableVoices:
				driver.voice = voice
			else:
				log.info("Multi Voice Router: %s no longer has the voice %s" % (driver.name, voice))
		except Exception:
			log.debugWarning("Multi Voice Router: could not choose the voice %s" % voice, exc_info=True)

	def _applySettings(self, driver, language):
		"""Give the chosen synthesizer this driver's rate, pitch and volume.

		A language with a value of its own gets that value; a language left on
		"use NVDA's own" gets what NVDA shows for this synthesizer, so the
		NVDA plus Control plus arrows ring keeps working as it always has.
		"""
		for setting in ("rate", "pitch", "volume"):
			try:
				if not driver.isSupported(setting):
					continue
				value = int(confValue("%s_%s" % (setting, language), FOLLOW_NVDA))
				if value < 0:
					value = getattr(self, setting)
				setattr(driver, setting, value)
			except Exception:
				log.debugWarning("Multi Voice Router: could not set %s" % setting, exc_info=True)

	# Speaking.

	def _split(self, speechSequence):
		"""Split a sequence into (language, items) pieces at each language change.

		Every piece is kept, even one with no text: it can still carry an index,
		and NVDA waits for that index before it moves on.
		"""
		segments = []
		language = languageKey(confValue("defaultLanguage", "en")) or "en"
		if not bool(confValue("routing", True)):
			# Routing off means everything through the default language's
			# synthesizer, whatever language commands arrive from elsewhere.
			items = [item for item in (speechSequence or ()) if not isinstance(item, LangChangeCommand)]
			return [(language, items)] if items else []
		items = []
		for item in speechSequence or ():
			if isinstance(item, LangChangeCommand):
				if items:
					segments.append((language, items))
					items = []
				language = languageKey(item.lang) or language
				continue
			items.append(item)
		if items:
			segments.append((language, items))
		return segments

	def _filterFor(self, driver, items):
		"""Keep what the synthesizer behind this one can use, and nothing else."""
		supported = tuple(getattr(driver, "supportedCommands", ()) or ())
		kept = []
		for item in items:
			if isinstance(item, (str, IndexCommand)):
				kept.append(item)
				continue
			if isinstance(item, LangChangeCommand):
				# Already used to choose the synthesizer.
				continue
			if supported and any(isinstance(item, command) for command in supported):
				kept.append(item)
			# Anything else this synthesizer cannot use is dropped, rather than
			# handed over to fail there.
		return kept

	def _pending(self):
		"""How many pieces are still being spoken."""
		return sum(len(pieces) for pieces in self._awaiting.values())

	def _notifyDone(self):
		try:
			synthDoneSpeaking.notify(synth=self)
		except Exception:
			log.debugWarning("Multi Voice Router: could not report the end of speech", exc_info=True)

	def _reportIndexes(self, items):
		"""Report the indexes of a piece nothing could speak.

		NVDA waits for each index before it moves on, so a piece that is dropped
		without this stops all speech until the next interrupt.
		"""
		for item in items:
			if not isinstance(item, IndexCommand):
				continue
			try:
				synthIndexReached.notify(synth=self, index=item.index)
			except Exception:
				log.debugWarning("Multi Voice Router: could not report an index", exc_info=True)

	def _forget(self, name, generation):
		"""Stop waiting for a piece a synthesizer failed to take."""
		pending = self._awaiting.get(name)
		if pending:
			try:
				pending.remove(generation)
			except ValueError:
				pass

	def _speakPiece(self, language, items, generation):
		"""Hand one piece to a live synthesizer. False when none could take it."""
		synthName, voice = choiceFor(language)
		tried = []
		for name, wantedVoice in ((synthName, voice), (FALLBACK_SYNTH, None)):
			if not name:
				continue
			name = self._resolvedName(name)
			if name in tried:
				continue
			tried.append(name)
			driver = self._driver(name)
			if driver is None:
				continue
			try:
				if wantedVoice:
					self._chooseVoice(driver, wantedVoice)
				self._applySettings(driver, language)
				piece = self._filterFor(driver, items)
				self._awaiting.setdefault(name, []).append(generation)
				driver.speak(piece)
				return True
			except Exception:
				self._forget(name, generation)
				log.error("Multi Voice Router: %s failed to speak %s" % (name, language), exc_info=True)
		self._reportIndexes(items)
		return False

	def speak(self, speechSequence):
		generation = self._generation
		started = 0
		for language, items in self._split(speechSequence):
			if not hasText(items):
				# Nothing to say, but its indexes are still owed to NVDA.
				self._reportIndexes(items)
				continue
			if self._speakPiece(language, items, generation):
				started += 1
		if started == 0 and self._pending() == 0:
			# Nothing was spoken, so nothing will report the end of this
			# utterance: NVDA would wait for it for ever.
			self._notifyDone()

	def cancel(self):
		# Anything still on its way from a synthesizer belongs to an utterance
		# NVDA has already given up on.
		self._generation += 1
		self._awaiting = {}
		for name, driver in list(self._drivers.items()):
			if driver is None:
				continue
			try:
				driver.cancel()
			except Exception:
				log.debugWarning("Multi Voice Router: could not silence %s" % name, exc_info=True)

	def pause(self, switch):
		for name, driver in list(self._drivers.items()):
			if driver is None:
				continue
			try:
				driver.pause(switch)
			except Exception:
				log.debugWarning("Multi Voice Router: could not pause %s" % name, exc_info=True)

	# NVDA's own notifications, passed on from the synthesizers behind this one.

	def _isMine(self, synth):
		return self._nameOf(synth) is not None

	def _onIndexReached(self, synth=None, index=None):
		try:
			if not self._isMine(synth):
				return
			synthIndexReached.notify(synth=self, index=index)
		except Exception:
			log.debugWarning("Multi Voice Router: could not pass on an index", exc_info=True)

	def _onDoneSpeaking(self, synth=None):
		try:
			name = self._nameOf(synth)
			if name is None:
				return
			pending = self._awaiting.get(name)
			if not pending:
				# A late report, from a piece cancelled since, or from a
				# synthesizer NVDA is no longer waiting on. Passing it on would
				# let NVDA move on before the speech it is hearing has ended.
				return
			generation = pending.pop(0)
			if generation != self._generation:
				return
			if self._pending() == 0:
				self._notifyDone()
		except Exception:
			log.debugWarning("Multi Voice Router: could not pass on the end of speech", exc_info=True)

	# The settings NVDA shows for this synthesizer. They are plain properties
	# rather than NVDA's auto-settings helpers, so what is stored is always what
	# this file reads back.

	@property
	def voice(self):
		return self._voice

	@voice.setter
	def voice(self, value):
		language = languageKey(value)
		if language is None:
			log.debugWarning(
				"Multi Voice Router: %r is not one of the languages this synthesizer routes; keeping %s"
				% (value, self._voice),
			)
			return
		self._voice = language
		setConfValue("defaultLanguage", language)

	def _getAvailableVoices(self):
		voices = collections.OrderedDict()
		for language in LANGUAGES:
			synthName, voice = choiceFor(language)
			if synthName and voice:
				label = _("%s, from %s, voice %s") % (language, synthName, voice)
			elif synthName:
				label = _("%s, from %s") % (language, synthName)
			else:
				label = _("%s, not set yet") % language
			voices[language] = VoiceInfo(language, label, language)
		return voices

	@property
	def availableVoices(self):
		return self._getAvailableVoices()

	@property
	def rate(self):
		return int(confValue("rate", 50))

	@rate.setter
	def rate(self, value):
		setConfValue("rate", max(0, min(100, int(value))))

	@property
	def pitch(self):
		return int(confValue("pitch", 50))

	@pitch.setter
	def pitch(self, value):
		setConfValue("pitch", max(0, min(100, int(value))))

	@property
	def volume(self):
		return int(confValue("volume", 100))

	@volume.setter
	def volume(self, value):
		setConfValue("volume", max(0, min(100, int(value))))


registerConfig()
