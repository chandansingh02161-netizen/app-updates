# Volume Adjust: the volumes the ring can move through.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""One class per volume Windows or NVDA actually exposes.

A target reads its value when it is asked and never remembers one, so what is
spoken is what the machine reports at that moment. A target that cannot work
on this machine reports itself as unavailable instead of guessing a number.
"""

import config
import logHandler
import synthDriverHandler

from . import audio
from .ring import MuteRow

log = logHandler.log

SECTION = "volumeAdjust"

# The value a muted target goes back to when it is unmuted and no earlier
# value is known.
DEFAULT_UNMUTE_LEVEL = 50

# The level each mute-able target came back to, for the life of NVDA. The ring
# rebuilds its targets as devices and apps come and go, so a level kept on the
# target itself would be lost between two presses, and unmuting would jump to
# the default instead of the level the user had.
REMEMBERED = {}


def confValue(key, default=None):
	"""Read one of our own settings, falling back to the default."""
	try:
		return config.conf[SECTION][key]
	except Exception:
		return default


def baseSection():
	"""Our settings in NVDA's base configuration, not in the active profile.

	The note that we muted the speech volume has to be found at every start, and
	a profile that switches itself on would otherwise hide it: the voice would
	stay silent with nothing left to put it back.
	"""
	try:
		profiles = config.conf.profiles
		if profiles:
			base = profiles[0]
			if SECTION not in base:
				# A base configuration that has never held our settings would
				# otherwise fall through to the active profile, which is the very
				# thing this function exists to avoid.
				base[SECTION] = {}
			return base[SECTION]
	except Exception:
		log.debugWarning("Volume Adjust: could not reach the base configuration", exc_info=True)
	return config.conf[SECTION]


def baseConfValue(key, default=None):
	try:
		return baseSection()[key]
	except Exception:
		return default


def rememberMute(level):
	"""Record that we muted the speech volume, and the level to come back to.

	This is our own note, never NVDA's: the muted zero itself is written
	nowhere, so a restart always has a voice to work with.
	"""
	try:
		section = baseSection()
		section["speechLevelBeforeMute"] = max(1, min(100, int(level)))
		section["speechMutedByUs"] = True
	except Exception:
		log.debugWarning("Volume Adjust: could not record the muted speech volume", exc_info=True)


def rememberAudibleLevel(level):
	"""Record that the speech volume is audible again."""
	try:
		section = baseSection()
		section["speechLevelBeforeMute"] = max(1, min(100, int(level)))
		section["speechMutedByUs"] = False
	except Exception:
		log.debugWarning("Volume Adjust: could not record the speech volume", exc_info=True)


def repairMutedSpeech():
	"""Put the speech volume back if an earlier version saved it muted.

	Version 1.0.0 wrote the muted zero into NVDA's own settings, so NVDA could
	start with no speech at all and the user could not hear his way back to the
	entry that would undo it. This runs at startup, before anything is spoken.
	"""
	try:
		if not baseConfValue("speechMutedByUs", False):
			return False
	except Exception:
		return False
	try:
		level = int(baseConfValue("speechLevelBeforeMute", DEFAULT_UNMUTE_LEVEL))
	except Exception:
		level = DEFAULT_UNMUTE_LEVEL
	level = max(1, min(100, level))
	try:
		synth = synthDriverHandler.getSynth()
	except Exception:
		synth = None
	if synth is None:
		# Nothing to repair yet: the flag stays, so the next start tries again.
		return False
	try:
		saved = int(config.conf["speech"][synth.name]["volume"])
	except Exception:
		saved = None
	if saved is None or saved > 0:
		# NVDA did not load a muted voice, so there is nothing to undo. The
		# note is dropped rather than left to fire on some later start.
		rememberAudibleLevel(level)
		return False
	restored = False
	try:
		synth.volume = level
		restored = True
	except Exception:
		log.debugWarning("Volume Adjust: could not set the speech volume", exc_info=True)
	try:
		config.conf["speech"][synth.name]["volume"] = level
		restored = True
	except Exception:
		log.debugWarning("Volume Adjust: could not save the speech volume", exc_info=True)
	if restored:
		log.info("Volume Adjust: the speech volume was muted at the last close, put back to %d percent" % level)
		rememberAudibleLevel(level)
	return restored


class BaseTarget:
	"""One volume in the ring."""

	key = ""
	kind = "device"

	def label(self):
		raise NotImplementedError

	def level(self):
		return None

	def setLevel(self, percent):
		return False

	def muted(self):
		return None

	def setMuted(self, mute):
		return False

	def available(self):
		return self.level() is not None

	def _toggleByLevel(self, mute, remember):
		"""Mute by setting the volume to zero, and come back to the old value."""
		if mute:
			level = self.level()
			if level is None:
				return False
			if level > 0:
				remember["level"] = level
			return self.setLevel(0)
		return self.setLevel(remember.get("level") or DEFAULT_UNMUTE_LEVEL)


def deviceName(device):
	"""What Windows calls a device, or None.

	A name is not worth a failed press: reading one from a device that has just
	been unplugged can raise, and getattr's default only covers a missing
	attribute, not a property that throws.
	"""
	if device is None:
		return None
	try:
		name = getattr(device, "FriendlyName", None)
	except Exception:
		log.debugWarning("Volume Adjust: could not read a device name", exc_info=True)
		return None
	return name or None


class SystemTarget(BaseTarget):
	"""The default playback device: what Windows calls the speaker volume."""

	key = "system"

	def __init__(self):
		self._device = None
		self._resolved = False

	def device(self):
		"""The default playback device, asked for once for this press.

		Asking again for the name and then for each value could land on a
		different device if Windows switches the default in between, and the row
		would then name one device while another one was changed.
		"""
		if not self._resolved:
			self._resolved = True
			self._device = audio.defaultOutput()
		return self._device

	def deviceName(self):
		return deviceName(self.device())

	def label(self):
		# Named after the device it moves, so a headset or a speaker that was
		# just plugged in is heard as the device the computer volume belongs to
		# instead of a plain "System volume" that could be either.
		name = self.deviceName()
		if name:
			return _("System volume, %s") % name
		return _("System volume")

	def _volume(self):
		device = self.device()
		if device is None:
			return None
		return audio.EndpointVolume(device)

	def level(self):
		volume = self._volume()
		return None if volume is None else volume.level()

	def setLevel(self, percent):
		volume = self._volume()
		return False if volume is None else volume.setLevel(percent)

	def muted(self):
		volume = self._volume()
		return None if volume is None else volume.muted()

	def setMuted(self, mute):
		volume = self._volume()
		return False if volume is None else volume.setMuted(mute)


class OutputDeviceTarget(BaseTarget):
	"""One more playback device, other than the default one."""

	keyPrefix = "device:"

	def __init__(self, device):
		self._device = device
		self.key = self.keyPrefix + (audio.deviceId(device) or "")


	def deviceName(self):
		return deviceName(self._device)

	def label(self):
		name = self.deviceName()
		if not name:
			return _("Output device volume")
		return _("%s volume") % name

	def _volume(self):
		return audio.EndpointVolume(self._device)

	def level(self):
		return self._volume().level()

	def setLevel(self, percent):
		return self._volume().setLevel(percent)

	def muted(self):
		return self._volume().muted()

	def setMuted(self, mute):
		return self._volume().setMuted(mute)


class MicrophoneTarget(BaseTarget):
	"""The default recording device."""

	key = "microphone"

	def label(self):
		return _("Microphone volume")

	def _volume(self):
		device = audio.defaultInput()
		if device is None:
			return None
		return audio.EndpointVolume(device)

	def level(self):
		volume = self._volume()
		return None if volume is None else volume.level()

	def setLevel(self, percent):
		volume = self._volume()
		return False if volume is None else volume.setLevel(percent)

	def muted(self):
		volume = self._volume()
		return None if volume is None else volume.muted()

	def setMuted(self, mute):
		volume = self._volume()
		return False if volume is None else volume.setMuted(mute)


class AppTarget(BaseTarget):
	"""The audio session of the application in front."""

	key = "app"

	def __init__(self, session, name=None):
		self._session = session
		# What Windows calls the session is what the user sees in the volume
		# mixer, so that is the name spoken. The application's own module name,
		# always lower case, is the fallback and the key: it is the same on every
		# press, so the row stays selected while the ring is rebuilt.
		self._name = audio.sessionLabel(session) or name
		if name:
			self.key = "app:" + name
		elif self._name:
			self.key = "app:" + self._name
		else:
			self.key = "app:%s" % (audio.sessionProcessId(session),)

	def label(self):
		if self._name:
			return _("App volume, %s") % self._name
		return _("App volume")

	def _volume(self):
		return audio.SessionVolume(self._session)

	def level(self):
		return self._volume().level()

	def setLevel(self, percent):
		return self._volume().setLevel(percent)

	def muted(self):
		return self._volume().muted()

	def setMuted(self, mute):
		return self._volume().setMuted(mute)


class SpeechTarget(BaseTarget):
	"""The volume of the synthesizer NVDA speaks with."""

	key = "speech"

	def __init__(self):
		self._remember = REMEMBERED.setdefault("speech", {})

	def _synth(self):
		try:
			synth = synthDriverHandler.getSynth()
		except Exception:
			log.debugWarning("Volume Adjust: could not get the synthesizer", exc_info=True)
			return None
		if synth is None:
			return None
		try:
			# NVDA's own test for whether a synthesizer has a setting. There is
			# no list of setting names to read instead.
			if not synth.isSupported("volume"):
				return None
		except Exception:
			log.debugWarning("Volume Adjust: could not ask the synthesizer what it supports", exc_info=True)
			return None
		return synth

	def label(self):
		return _("NVDA speech volume")

	def level(self):
		synth = self._synth()
		if synth is None:
			return None
		try:
			return int(synth.volume)
		except Exception:
			log.debugWarning("Volume Adjust: could not read the speech volume", exc_info=True)
			return None

	def setLevel(self, percent):
		synth = self._synth()
		if synth is None:
			return False
		value = max(0, min(100, int(percent)))
		try:
			before = int(synth.volume)
		except Exception:
			before = None
		try:
			synth.volume = value
		except Exception:
			log.debugWarning("Volume Adjust: could not set the speech volume", exc_info=True)
			return False
		if value == 0:
			# A muted voice is never saved anywhere. NVDA would then start with
			# no speech at all, and the user could not hear his way back to the
			# ring entry that would undo it, so the mute lives in memory only and
			# the last audible level stays in NVDA's own settings.
			if before:
				rememberMute(before)
			else:
				rememberMute(confValue("speechLevelBeforeMute", DEFAULT_UNMUTE_LEVEL))
			return True
		try:
			# Keep NVDA's own saved value in step, so the change survives a restart.
			config.conf["speech"][synth.name]["volume"] = value
		except Exception:
			log.debugWarning("Volume Adjust: could not save the speech volume", exc_info=True)
		rememberAudibleLevel(value)
		return True

	def muted(self):
		level = self.level()
		return None if level is None else level == 0

	def setMuted(self, mute):
		return self._toggleByLevel(mute, self._remember)


class SoundsTarget(BaseTarget):
	"""The volume of NVDA's own sounds, such as the focus beeps."""

	key = "sounds"

	def __init__(self):
		self._remember = REMEMBERED.setdefault("sounds", {})

	def label(self):
		return _("NVDA sounds volume")

	def level(self):
		try:
			return int(config.conf["audio"]["soundVolume"])
		except Exception:
			log.debugWarning("Volume Adjust: could not read the NVDA sounds volume", exc_info=True)
			return None

	def setLevel(self, percent):
		try:
			config.conf["audio"]["soundVolume"] = max(0, min(100, int(percent)))
			return True
		except Exception:
			log.debugWarning("Volume Adjust: could not set the NVDA sounds volume", exc_info=True)
			return False

	def muted(self):
		level = self.level()
		return None if level is None else level == 0

	def setMuted(self, mute):
		return self._toggleByLevel(mute, self._remember)

	def followsVoice(self):
		"""True when NVDA takes the sounds volume from the speech volume."""
		try:
			return bool(config.conf["audio"]["soundVolumeFollowsVoice"])
		except Exception:
			return False


def _findSession(sessions, processId, name):
	"""The session for this process, or failing that, for this name."""
	for session in sessions:
		if processId is not None and audio.sessionProcessId(session) == processId:
			return session
	if name:
		# Some apps play their sound from a child process, so fall back to the name.
		for session in sessions:
			label = audio.sessionLabel(session)
			if label and label.lower().startswith(name.lower()):
				return session
	return None


def appTargetFor(processId, name=None):
	"""The audio session of the app in front, or None when it has none."""
	if processId is None and name is None:
		return None
	found = _findSession(audio.sessions(), processId, name)
	if found is None:
		# An app sent to a device of its own, in Windows Settings, plays there
		# and has no session on the default device.
		found = _findSession(audio.sessionsOnOtherDevices(), processId, name)
	if found is None:
		return None
	target = AppTarget(found, name)
	if not target.available():
		return None
	return target


def otherOutputTargets():
	"""Every playback device except the default one."""
	defaultId = audio.deviceId(audio.defaultOutput())
	targets = []
	for device in audio.outputDevices():
		thisId = audio.deviceId(device)
		if thisId is None:
			# Without an identifier the row could not be told apart from another
			# one, and could not be found again after a rebuild. Left out until
			# the device answers properly, which the next rebuild asks again.
			continue
		if defaultId is not None and thisId == defaultId:
			continue
		targets.append(OutputDeviceTarget(device))
	return targets


def buildTargets(foreground=None, includeMute=True):
	"""The ring, in order: system, speech, sounds, app, microphone, devices, Mute."""
	targets = [SystemTarget(), SpeechTarget()]
	sounds = SoundsTarget()
	if not sounds.followsVoice():
		# When NVDA takes its sounds volume from the speech volume, changing the
		# sounds volume on its own does nothing, so the entry is left out instead
		# of being spoken and then ignored.
		targets.append(sounds)
	if confValue("includeApp", True) and foreground is not None:
		try:
			front = foreground()
		except Exception:
			log.debugWarning("Volume Adjust: could not read the app in front", exc_info=True)
			front = None
		if front:
			processId, name = front
			try:
				appTarget = appTargetFor(processId, name)
			except Exception:
				# Every other step here is guarded: one failing step must never
				# empty the whole ring and leave every volume key answering that
				# there is nothing to control.
				log.debugWarning("Volume Adjust: could not find the app in front", exc_info=True)
				appTarget = None
			if appTarget is not None:
				targets.append(appTarget)
	if confValue("includeMic", True):
		microphone = MicrophoneTarget()
		if microphone.available():
			targets.append(microphone)
	if confValue("includeOtherDevices", True):
		try:
			targets.extend(otherOutputTargets())
		except Exception:
			log.debugWarning("Volume Adjust: could not add the other devices", exc_info=True)
	if includeMute:
		# Always last, so it is never in the way of the volumes: the switch that
		# silences the whole computer, reached like any other row.
		targets.append(MuteRow(SystemTarget()))
	return targets
