# Volume Adjust: every volume Windows exposes, from any screen.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Volume Adjust.

Two families of keys:

* the real volume keys held with NVDA and shift change the computer volume;
* the volume ring, on NVDA plus the Windows key and the arrows, moves through
  the computer volume, the NVDA speech volume, the NVDA sounds volume, the app
  in front, the microphone and any other output device, and changes whichever
  one is selected.

Nothing here needs an administrator, a network connection or a file outside
NVDA's own configuration, and nothing is changed until a key is pressed.
"""

import functools
import os
import time

import addonHandler

addonHandler.initTranslation()

import config
import core
import globalPluginHandler
import gui
import logHandler
import ui
from scriptHandler import script

from . import updater
from .announce import Announcer
from .ring import Ring, describe
from .targets import SECTION, SystemTarget, buildTargets, confValue, repairMutedSpeech

log = logHandler.log

VERSION = "1.1.4"

#: The user's WhatsApp group, opened only when he activates the menu item.
WA_LINK = "https://chat.whatsapp.com/HrmfljANpbkFkM7K66bY4N?s=cl&p=a&iam=2"

#: Every key this add-on takes by default, in one place, so a later version can
#: move them and so the startup check knows what to look for.
DEFAULT_GESTURES = (
	"kb:nvda+shift+volumeup",
	"kb:nvda+shift+volumedown",
	"kb:nvda+shift+volumemute",
	"kb:nvda+windows+rightarrow",
	"kb:nvda+windows+leftarrow",
	"kb:nvda+windows+uparrow",
	"kb:nvda+windows+downarrow",
	"kb:nvda+windows+m",
	"kb:nvda+windows+enter",
	"kb:nvda+shift+medianexttrack",
	"kb:nvda+shift+mediaprevtrack",
)

CONFIG_SPEC = {
	"volumeStep": "integer(default=5,min=1,max=25)",
	"includeApp": "boolean(default=True)",
	"includeMic": "boolean(default=True)",
	"includeOtherDevices": "boolean(default=True)",
	"showStartupHint": "boolean(default=True)",
	# The date of the last automatic update check, and a version the user has
	# already been told about, so the same notice is not repeated every start.
	"lastUpdateCheck": "string(default=\"\")",
	"notifiedVersion": "string(default=\"\")",
	# Our own note that we muted the speech volume, and the level to put back.
	# The mute itself is never saved: see targets.repairMutedSpeech.
	"speechMutedByUs": "boolean(default=False)",
	"speechLevelBeforeMute": "integer(default=50,min=1,max=100)",
}

#: Seconds after NVDA starts before the checks run, so they never slow startup.
STARTUP_CHECK_DELAY = 3000

#: The first run hint waits much longer, and then waits for the voice to fall
#: quiet, so it never cuts into what NVDA is already saying.
HINT_DELAY = 15000
HINT_RETRY_DELAY = 3000
HINT_RETRIES = 10

#: The update check runs later still, in a worker thread, and only once a day.
UPDATE_CHECK_DELAY = 25000

#: How long the ring counts as open after the last ring key, in seconds. M only
#: mutes while it is open, so a key pressed by accident with the chord does
#: nothing rather than silencing the machine.
RING_SESSION_SECONDS = 6.0

#: How long to wait for the voice to finish before a mute is applied anyway,
#: and how often to look. Muting without a spoken warning is the one thing this
#: add-on must never do, but neither may the mute be lost.
MUTE_POLL_MS = 120
MUTE_WAIT_MAX_MS = 8000

#: Our own module, so the conflict check can tell our keys from anyone else's.
#: This is compared exactly: the community Volume Adjustment add-on lives in
#: globalPlugins.volumeAdjustment, which merely starts with the same letters.
OWN_MODULE = __name__


def _guarded(method):
	"""Never let one failing press take NVDA down with it."""

	@functools.wraps(method)
	def wrapper(self, gesture):
		try:
			method(self, gesture)
		except Exception:
			log.error("Volume Adjust: %s failed" % method.__name__, exc_info=True)
			try:
				ui.message(_("Volume control failed. The NVDA log has the details."))
			except Exception:
				pass

	return wrapper


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = _("Volume Adjust")

	def __init__(self):
		super().__init__()
		try:
			config.conf.spec[SECTION] = dict(CONFIG_SPEC)
		except Exception:
			log.error("Volume Adjust: could not register the settings", exc_info=True)
		try:
			# Before anything is spoken: undo a speech volume an earlier version
			# saved while muted, or this start would have no voice at all.
			repairMutedSpeech()
		except Exception:
			log.error("Volume Adjust: could not repair the speech volume", exc_info=True)
		self._announcer = Announcer(ui.message, scheduler=self._announceSchedule)
		self._ring = Ring(
			lambda: buildTargets(self._foregroundApp),
			stepProvider=self._step,
		)
		self._menuItems = []
		self._panelClass = None
		self._handles = []
		# When the ring was last used. M only acts while it is open.
		self._ringOpenUntil = 0.0
		# The wait for the voice to finish before a mute is applied.
		self._muteHandle = None
		self._pendingMute = None
		self._addMenuItems()
		self._addSettingsPanel()
		self._schedule(STARTUP_CHECK_DELAY, self._startupChecks)
		self._schedule(UPDATE_CHECK_DELAY, self._startupUpdateCheck)

	def _schedule(self, delay, func, *args, track=True):
		"""A delayed call that terminate can cancel, so a disabled add-on stays quiet.

		A tracked call has to survive on its own, such as the first run hint or the
		update result. The mute wait is not tracked: it keeps its own handle, so the
		list of tracked calls never grows and no live call is ever dropped from it.
		"""
		try:
			handle = core.callLater(delay, func, *args)
			if track:
				self._handles.append(handle)
			return handle
		except Exception:
			log.debugWarning("Volume Adjust: could not schedule a check", exc_info=True)
			return None

	def terminate(self):
		if self._muteHandle is not None:
			try:
				self._muteHandle.Stop()
			except Exception:
				pass
			self._muteHandle = None
		for handle in self._handles:
			try:
				handle.Stop()
			except Exception:
				pass
		self._handles = []
		self._removeMenuItems()
		self._removeSettingsPanel()
		super().terminate()

	# Everything below is about this add-on's own surfaces.

	def _addMenuItems(self):
		try:
			import wx

			menu = gui.mainFrame.sysTrayIcon.toolsMenu
			about = menu.Append(wx.ID_ANY, _("About Volume Adjust version %s") % VERSION)
			join = menu.Append(wx.ID_ANY, _("Volume Adjust: Join our WhatsApp group (opens WhatsApp)"))
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onAbout, about)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onJoin, join)
			self._menuItems = [about, join]
		except Exception:
			log.error("Volume Adjust: could not add the menu items", exc_info=True)

	def _removeMenuItems(self):
		try:
			menu = gui.mainFrame.sysTrayIcon.toolsMenu
			for item in self._menuItems:
				menu.Remove(item)
		except Exception:
			pass
		self._menuItems = []

	def _addSettingsPanel(self):
		try:
			# NVDA's settings classes live in gui.settingsDialogs, plural. The
			# singular name has never existed, and a swallowed ImportError here
			# would hide the page from the Settings dialog for good.
			from gui.settingsDialogs import NVDASettingsDialog

			from .settingsPanel import VolumeAdjustPanel

			if VolumeAdjustPanel not in NVDASettingsDialog.categoryClasses:
				NVDASettingsDialog.categoryClasses.append(VolumeAdjustPanel)
			self._panelClass = VolumeAdjustPanel
		except Exception:
			log.error("Volume Adjust: could not add the settings page", exc_info=True)

	def _removeSettingsPanel(self):
		if self._panelClass is None:
			return
		try:
			from gui.settingsDialogs import NVDASettingsDialog

			NVDASettingsDialog.categoryClasses.remove(self._panelClass)
		except Exception:
			pass
		self._panelClass = None

	def _onAbout(self, evt):
		try:
			gui.messageBox(
				_(
					"Volume Adjust version %s.\n\n"
					"Computer volume: NVDA plus shift plus volume up, volume down or volume mute.\n"
					"Volume ring: NVDA plus Windows plus right and left to choose a volume, "
					"up and down to change it, M to mute it, and Enter to turn the row in front "
					"on or off, which is how the Mute row at the end works. M only acts while the "
					"ring is open.\n\n"
					"Every key can be changed in NVDA menu, Preferences, Input gestures, "
					"category Volume Adjust.\n\n"
					"This is not the Volume Adjustment add-on. If that one is installed too, "
					"it has its own keys and both can be used.\n\n"
					"Updates: NVDA menu, Preferences, Settings, Volume Adjust, Check for updates now. "
					"That reads a small version file, downloads the new add-on only when you ask it to, "
					"checks it against its published SHA-256, and then opens it for installation.\n\n"
					"Nothing here needs an administrator. Only the update check uses the internet, and "
					"it runs at most once a day.\n\n"
					"When something goes wrong, NVDA menu, Tools, View log shows the details.\n\n"
					"Join our WhatsApp group: %s"
				)
				% (VERSION, WA_LINK),
				_("About Volume Adjust"),
			)
		except Exception:
			log.error("Volume Adjust: could not show the about box", exc_info=True)

	def _onJoin(self, evt):
		try:
			os.startfile(WA_LINK)  # opens only when the user activates this item
		except Exception:
			log.error("Volume Adjust: could not open WhatsApp", exc_info=True)
			self._say(_("Could not open WhatsApp"))

	# Startup checks.

	def _startupChecks(self):
		self._checkGestureConflicts()
		if not confValue("showStartupHint", True):
			return
		self._schedule(HINT_DELAY, self._firstRunHint)

	def _checkGestureConflicts(self):
		"""Tell the user once if another add-on already owns one of our keys."""
		try:
			from inputCore import manager

			mappings = manager.getAllGestureMappings()
		except Exception:
			log.debugWarning("Volume Adjust: could not read the gesture map", exc_info=True)
			return
		ours = {gesture.lower() for gesture in DEFAULT_GESTURES}
		conflicts = []
		try:
			for commands in mappings.values():
				for info in commands.values():
					moduleName = getattr(info, "moduleName", "") or ""
					if moduleName == OWN_MODULE or moduleName.startswith(OWN_MODULE + "."):
						continue
					for gesture in getattr(info, "gestures", ()) or ():
						identifier = getattr(gesture, "identifier", gesture)
						if not isinstance(identifier, str):
							continue
						if identifier.lower() in ours:
							conflicts.append((identifier, getattr(info, "displayName", "") or "?"))
		except Exception:
			log.debugWarning("Volume Adjust: the gesture scan failed", exc_info=True)
			return
		if not conflicts:
			return
		log.info("Volume Adjust: keys already used by something else: %s" % conflicts)
		identifier, name = conflicts[0]
		self._say(
			_(
				"Volume Adjust: %s is already used by %s. "
				"Change either one in NVDA menu, Preferences, Input gestures.",
			)
			% (identifier, name),
		)

	def _firstRunHint(self, tries=0):
		if not confValue("showStartupHint", True):
			return
		if self._speechIsBusy():
			if tries < HINT_RETRIES:
				self._schedule(HINT_RETRY_DELAY, self._firstRunHint, tries + 1)
				return
			# The voice never fell quiet. The hint still has to be said once.
		try:
			config.conf[SECTION]["showStartupHint"] = False
		except Exception:
			log.debugWarning("Volume Adjust: could not clear the first run hint", exc_info=True)
		self._say(
			_(
				"Volume Adjust is ready. NVDA plus shift plus volume up or down changes the computer volume. "
				"NVDA plus Windows plus the arrows moves through the other volumes.",
			),
		)

	def _startupUpdateCheck(self):
		"""Look for a newer version once a day, without ever blocking NVDA."""
		try:
			today = time.strftime("%Y-%m-%d")
		except Exception:
			return
		if confValue("lastUpdateCheck", "") == today:
			return
		try:
			config.conf[SECTION]["lastUpdateCheck"] = today
		except Exception:
			log.debugWarning("Volume Adjust: could not record the update check", exc_info=True)

		def work():
			return updater.check(VERSION)

		updater.inBackground(work, done=self._updateChecked, scheduler=self._schedule)

	def _updateChecked(self, info):
		if info is None:
			return
		if confValue("notifiedVersion", "") == info.version:
			return
		try:
			config.conf[SECTION]["notifiedVersion"] = info.version
		except Exception:
			log.debugWarning("Volume Adjust: could not record the announced version", exc_info=True)
		self._say(
			_(
				"Volume Adjust version %s is available. You have %s. Open NVDA menu, Preferences, "
				"Settings, Volume Adjust, and choose Check for updates now.",
			)
			% (info.version, VERSION),
		)

	def _announceSchedule(self, delay, func, *args):
		"""The announcer's delayed flush, tracked so terminate can stop it too."""
		return self._schedule(delay, func, *args)

	def _speechIsBusy(self):
		"""Whether NVDA is speaking now, so a message would cut it off.

		The function lives in speech.speech on every version this add-on supports.
		The speech package only re-exported it from 2026.3 on, so asking the
		package first would raise on 2026.1 and 2026.2, and a mute would then land
		before its own warning had been heard.
		"""
		try:
			from speech.speech import isSpeaking

			return bool(isSpeaking())
		except Exception:
			log.debugWarning("Volume Adjust: could not ask whether NVDA is speaking", exc_info=True)
		return False

	# Helpers.

	def _say(self, text):
		if text:
			self._announcer.announce(text)

	def _step(self):
		try:
			value = int(confValue("volumeStep", 5))
		except Exception:
			value = 5
		return max(1, min(100, value))

	def _foregroundApp(self):
		"""The process id and app name of the app in front, or None."""
		try:
			import api

			obj = api.getForegroundObject()
		except Exception:
			log.debugWarning("Volume Adjust: could not read the app in front", exc_info=True)
			return None
		if obj is None:
			return None
		processId = getattr(obj, "processID", None)
		name = None
		try:
			appModule = obj.appModule
		except Exception:
			appModule = None
		if appModule is not None:
			try:
				name = appModule.appName
			except Exception:
				name = None
		if processId is None and name is None:
			return None
		return processId, name

	def _changeSystemVolume(self, direction):
		target = SystemTarget()
		level = target.level()
		if level is None:
			self._say(_("The computer volume is not available"))
			return
		wanted = max(0, min(100, level + self._step() * direction))
		target.setLevel(wanted)
		readBack = target.level()
		self._say(describe(target, level=readBack if readBack is not None else wanted))

	def _moveInRing(self, direction):
		self._openRingSession()
		target = self._ring.next() if direction > 0 else self._ring.previous()
		notice = self._ring.takeNotice()
		if target is None:
			self._say(_("There is no volume to control"))
			return
		text = describe(target)
		if notice:
			# A device was unplugged or the default device changed: say what
			# went before the row the ring is on now.
			text = notice + " " + text
		self._say(text)

	def _changeRingVolume(self, direction):
		self._openRingSession()
		target, text = self._ring.change(direction)
		self._say(text)

	# The ring's open state. It is open for a few seconds after any ring key,
	# and M only mutes while it is open.

	def _openRingSession(self):
		self._ringOpenUntil = time.monotonic() + RING_SESSION_SECONDS

	def _ringIsOpen(self):
		return time.monotonic() < self._ringOpenUntil

	def _toggleRingMute(self):
		"""Mute or unmute the row in front, speaking before the sound goes."""
		target = self._ring.current()
		# Read here and not inside the toggle: every way out of this method has
		# to consume it, or it would be said again on some later, unrelated press.
		notice = self._ring.takeNotice()
		system = SystemTarget()
		try:
			computerMuted = system.muted()
		except Exception:
			computerMuted = None
		if computerMuted is True and not getattr(target, "isMuteRow", False):
			# The whole machine is silent, which is why NVDA is silent too. The
			# only useful thing this key can do is bring the sound back, whatever
			# row happens to be in front, and that works without hearing anything.
			system.setMuted(False)
			text = _("Unmuted.")
			if notice:
				text = notice + " " + text
			self._say(text)
			return
		if notice:
			# A row went since the last press. Nothing is muted on a row the user
			# has not heard: this press says what happened and what is in front.
			self._say(notice if target is None else notice + " " + describe(target))
			return
		target, text, goingMute = self._ring.toggleMute()
		if target is None or goingMute is None:
			self._say(text)
			return
		if goingMute:
			# The computer's mute silences NVDA as well, so the warning is
			# spoken first and the mute follows only once the voice has stopped.
			self._speakThen(text, target.setMuted, True)
			return
		target.setMuted(False)
		self._say(text)

	def _speakThen(self, text, action, argument, waited=0):
		"""Speak a message, then do something once the voice has finished.

		NVDA has no "speech finished" call, so this waits for its own speech to
		fall quiet, and gives up waiting after a limit: a mute the user asked for
		must still happen, and it is only applied after the message was queued.

		The change that is waiting is held in one place, so a second request
		applies the first one instead of dropping it, and a wait that cannot be
		scheduled any more applies it rather than losing it.
		"""
		if waited == 0:
			self._cancelMuteWait()
			self._announcer.sayNow(text)
			self._pendingMute = (action, argument)
			self._muteHandle = self._schedule(
				MUTE_POLL_MS,
				self._speakThen,
				text,
				action,
				argument,
				MUTE_POLL_MS,
				track=False,
			)
			if self._muteHandle is None:
				self._runPendingMute()
			return
		if waited >= MUTE_WAIT_MAX_MS or not self._speechIsBusy():
			self._muteHandle = None
			self._runPendingMute()
			return
		self._muteHandle = self._schedule(
			MUTE_POLL_MS,
			self._speakThen,
			text,
			action,
			argument,
			waited + MUTE_POLL_MS,
			track=False,
		)
		if self._muteHandle is None:
			# The wait cannot go on. The change still happens.
			self._runPendingMute()

	def _runPendingMute(self):
		"""Apply the change that was waiting to be heard, once."""
		pending = self._pendingMute
		self._pendingMute = None
		if pending is None:
			return
		action, argument = pending
		try:
			action(argument)
		except Exception:
			log.error("Volume Adjust: could not apply the change", exc_info=True)

	def _cancelMuteWait(self):
		"""Stop waiting for the voice, and apply what was waiting rather than drop it."""
		if self._muteHandle is not None:
			try:
				self._muteHandle.Stop()
			except Exception:
				pass
			self._muteHandle = None
		self._runPendingMute()

	# The computer volume, on the real volume keys.

	@script(
		description=_("Increases the computer volume"),
		gesture="kb:nvda+shift+volumeup",
	)
	@_guarded
	def script_volumeUp(self, gesture):
		self._changeSystemVolume(1)

	@script(
		description=_("Decreases the computer volume"),
		gesture="kb:nvda+shift+volumedown",
	)
	@_guarded
	def script_volumeDown(self, gesture):
		self._changeSystemVolume(-1)

	@script(
		description=_("Mutes or unmutes the computer volume"),
		gesture="kb:nvda+shift+volumemute",
	)
	@_guarded
	def script_volumeMute(self, gesture):
		target = SystemTarget()
		muted = target.muted()
		if muted is None:
			self._say(_("The computer volume is not available"))
			return
		if muted:
			target.setMuted(False)
			self._say(describe(target))
			return
		# Muting the computer silences NVDA too, so the warning comes first.
		self._speakThen(
			_("Muted. Press NVDA plus shift plus volume mute to unmute."),
			target.setMuted,
			True,
		)

	# The volume ring.

	@script(
		description=_("Moves to the next volume in the volume ring"),
		gestures=["kb:nvda+windows+rightarrow", "kb:nvda+shift+medianexttrack"],
	)
	@_guarded
	def script_nextVolume(self, gesture):
		self._moveInRing(1)

	@script(
		description=_("Moves to the previous volume in the volume ring"),
		gestures=["kb:nvda+windows+leftarrow", "kb:nvda+shift+mediaprevtrack"],
	)
	@_guarded
	def script_previousVolume(self, gesture):
		self._moveInRing(-1)

	@script(
		description=_("Raises the volume selected in the volume ring"),
		gesture="kb:nvda+windows+uparrow",
	)
	@_guarded
	def script_raiseVolume(self, gesture):
		self._changeRingVolume(1)

	@script(
		description=_("Lowers the volume selected in the volume ring"),
		gesture="kb:nvda+windows+downarrow",
	)
	@_guarded
	def script_lowerVolume(self, gesture):
		self._changeRingVolume(-1)

	@script(
		description=_("Mutes or unmutes the volume selected in the volume ring"),
		gesture="kb:nvda+windows+m",
	)
	@_guarded
	def script_muteVolume(self, gesture):
		# Only while the ring is open: an M pressed by accident, or the chord
		# pressed on its own, must not silence the machine with nobody knowing.
		# The key is always the NVDA plus Windows chord, never a bare M, so M on
		# its own does nothing anywhere.
		if not self._ringIsOpen():
			self._say(
				_(
					"The volume ring is not open. Press NVDA plus Windows plus an arrow first, then M.",
				),
			)
			return
		self._toggleRingMute()

	@script(
		description=_("Mutes or unmutes the volume selected in the volume ring, or turns the Mute row on and off"),
		gestures=["kb:nvda+windows+enter"],
	)
	@_guarded
	def script_toggleRingRow(self, gesture):
		# Enter works on the row in front, which is the Mute row when it is
		# selected, and it opens the ring if it was closed, so the way back from
		# a muted computer is always the same two keys.
		self._openRingSession()
		self._toggleRingMute()
