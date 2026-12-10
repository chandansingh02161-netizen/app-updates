# Volume Adjust: access to the Windows audio devices.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Windows audio access for Volume Adjust.

Every function here returns None or False instead of raising. A missing
device, a device unplugged in the middle of a press, or a COM failure can
therefore never break NVDA or leave a value half applied. Nothing on this
machine is changed until a script asks for a change.
"""

import logHandler

log = logHandler.log

try:
	from pycaw.utils import AudioSession, AudioUtilities
	from pycaw.constants import DEVICE_STATE, EDataFlow

	_IMPORT_ERROR = None
except Exception as exc:  # the NVDA build does not carry the audio library
	AudioSession = None
	AudioUtilities = None
	DEVICE_STATE = None
	EDataFlow = None
	_IMPORT_ERROR = exc
	log.error("Volume Adjust: the Windows audio library is unavailable: %s" % exc)

try:
	# Only needed to reach the sessions of a device that is not the default one.
	# Asked for separately, so a build without this name still controls devices.
	from pycaw.api.audiopolicy import IAudioSessionControl2
except Exception:
	IAudioSessionControl2 = None


def available():
	"""Whether the Windows audio library could be loaded at all."""
	return AudioUtilities is not None


def _wrapDevice(device):
	"""Turn whatever pycaw handed back into an AudioDevice.

	GetSpeakers returns a ready AudioDevice while GetMicrophone returns a raw
	IMMDevice, so both shapes have to be accepted here.
	"""
	if device is None:
		return None
	try:
		wrapped = hasattr(device, "EndpointVolume")
	except Exception:
		# Asking a device that has just gone for its volume raises inside the
		# question itself. It is still the device pycaw handed us.
		wrapped = True
	if wrapped:
		return device
	try:
		return AudioUtilities.CreateDevice(device)
	except Exception:
		log.debugWarning("Volume Adjust: could not wrap an audio device", exc_info=True)
		return None


def defaultOutput():
	"""The default playback device, or None."""
	if AudioUtilities is None:
		return None
	try:
		return _wrapDevice(AudioUtilities.GetSpeakers())
	except Exception:
		log.debugWarning("Volume Adjust: no default playback device", exc_info=True)
		return None


def defaultInput():
	"""The default recording device, or None."""
	if AudioUtilities is None:
		return None
	try:
		return _wrapDevice(AudioUtilities.GetMicrophone())
	except Exception:
		log.debugWarning("Volume Adjust: no default recording device", exc_info=True)
		return None


def outputDevices():
	"""Every active playback device, the default one included."""
	if AudioUtilities is None:
		return []
	try:
		devices = AudioUtilities.GetAllDevices(
			data_flow=EDataFlow.eRender.value,
			device_state=DEVICE_STATE.ACTIVE.value,
		)
	except Exception:
		log.debugWarning("Volume Adjust: could not list playback devices", exc_info=True)
		return []
	return [device for device in devices if device is not None]


def deviceId(device):
	"""What Windows calls this device internally, or None.

	A device that has just been unplugged can raise on the way to its own
	identifier, and an identifier is not worth a failed press.
	"""
	if device is None:
		return None
	try:
		return getattr(device, "id", None)
	except Exception:
		log.debugWarning("Volume Adjust: could not read a device identifier", exc_info=True)
		return None


def _deviceSessions(device):
	"""The sessions Windows keeps for one playback device, or an empty list."""
	if AudioSession is None or IAudioSessionControl2 is None:
		return []
	try:
		enumerator = device.AudioSessionManager.GetSessionEnumerator()
		count = enumerator.GetCount()
	except Exception:
		log.debugWarning("Volume Adjust: could not list the sessions of a device", exc_info=True)
		return []
	found = []
	for index in range(count):
		try:
			control = enumerator.GetSession(index)
			if control is None:
				continue
			control = control.QueryInterface(IAudioSessionControl2)
			if control is None:
				continue
			found.append(AudioSession(control))
		except Exception:
			log.debugWarning("Volume Adjust: could not read one audio session", exc_info=True)
	return found


def sessions():
	"""Every audio session Windows reports for the default playback device."""
	if AudioUtilities is None:
		return []
	try:
		return AudioUtilities.GetAllSessions()
	except Exception:
		log.debugWarning("Volume Adjust: could not list audio sessions", exc_info=True)
		return []


def sessionsOnOtherDevices():
	"""The sessions of the playback devices that are not the default one.

	Windows keeps a separate session for each application on each playback
	device, and the list above only reaches the default device. An app playing
	through a headset while something else is the default would otherwise have
	no volume to change. Only asked for when the app was not found in the
	default device's list, so an ordinary press does no extra work.
	"""
	if AudioUtilities is None:
		return []
	found = []
	defaultId = deviceId(defaultOutput())
	for device in outputDevices():
		thisId = deviceId(device)
		if thisId is not None and thisId == defaultId:
			continue
		found.extend(_deviceSessions(device))
	return found


def sessionProcessId(session):
	try:
		return session.ProcessId
	except Exception:
		return None


def sessionLabel(session):
	"""A short spoken name for one audio session, or None."""
	try:
		name = session.DisplayName
	except Exception:
		name = None
	if name:
		return name
	try:
		process = session.Process
	except Exception:
		process = None
	if process is not None:
		try:
			return process.name()
		except Exception:
			pass
	return None


class EndpointVolume:
	"""Volume and mute of one playback or recording endpoint."""

	def __init__(self, device):
		self._device = device

	def level(self):
		try:
			return int(round(self._device.EndpointVolume.GetMasterVolumeLevelScalar() * 100))
		except Exception:
			log.debugWarning("Volume Adjust: could not read a device volume", exc_info=True)
			return None

	def setLevel(self, percent):
		try:
			value = max(0, min(100, int(percent))) / 100.0
			self._device.EndpointVolume.SetMasterVolumeLevelScalar(value, None)
			return True
		except Exception:
			log.debugWarning("Volume Adjust: could not set a device volume", exc_info=True)
			return False

	def muted(self):
		try:
			return bool(self._device.EndpointVolume.GetMute())
		except Exception:
			log.debugWarning("Volume Adjust: could not read the mute state", exc_info=True)
			return None

	def setMuted(self, mute):
		try:
			self._device.EndpointVolume.SetMute(bool(mute), None)
			return True
		except Exception:
			log.debugWarning("Volume Adjust: could not set the mute state", exc_info=True)
			return False


class SessionVolume:
	"""Volume and mute of one application's audio session."""

	def __init__(self, session):
		self._session = session

	def level(self):
		try:
			return int(round(self._session.SimpleAudioVolume.GetMasterVolume() * 100))
		except Exception:
			log.debugWarning("Volume Adjust: could not read an app volume", exc_info=True)
			return None

	def setLevel(self, percent):
		try:
			value = max(0, min(100, int(percent))) / 100.0
			self._session.SimpleAudioVolume.SetMasterVolume(value, None)
			return True
		except Exception:
			log.debugWarning("Volume Adjust: could not set an app volume", exc_info=True)
			return False

	def muted(self):
		try:
			return bool(self._session.SimpleAudioVolume.GetMute())
		except Exception:
			log.debugWarning("Volume Adjust: could not read an app mute state", exc_info=True)
			return None

	def setMuted(self, mute):
		try:
			self._session.SimpleAudioVolume.SetMute(bool(mute), None)
			return True
		except Exception:
			log.debugWarning("Volume Adjust: could not set an app mute state", exc_info=True)
			return False
