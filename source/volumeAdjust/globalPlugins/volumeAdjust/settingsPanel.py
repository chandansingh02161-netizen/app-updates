# Volume Adjust: the settings panel.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""The Volume Adjust page in NVDA's settings dialog."""

import os

import config
import core
import gui
import logHandler
import ui
import wx
from gui import guiHelper, nvdaControls
# NVDA's settings classes live in gui.settingsDialogs, plural.
from gui.settingsDialogs import SettingsPanel

from . import updater
from .targets import SECTION, confValue

log = logHandler.log


class VolumeAdjustPanel(SettingsPanel):
	title = _("Volume Adjust")
	panelDescription = _("Settings for the Volume Adjust add-on.")

	def makeSettings(self, sizer):
		from . import VERSION

		self._version = VERSION
		self._updateInfo = None
		helper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		try:
			initialStep = int(confValue("volumeStep", 5))
		except Exception:
			initialStep = 5
		self.stepSpin = helper.addLabeledControl(
			_("Volume step in percent"),
			nvdaControls.SelectOnFocusSpinCtrl,
			min=1,
			max=25,
			initial=max(1, min(25, initialStep)),
		)
		self.appCheck = helper.addItem(
			wx.CheckBox(self, label=_("Include the app in front in the volume ring")),
		)
		self.appCheck.SetValue(bool(confValue("includeApp", True)))
		self.micCheck = helper.addItem(
			wx.CheckBox(self, label=_("Include the microphone in the volume ring")),
		)
		self.micCheck.SetValue(bool(confValue("includeMic", True)))
		self.devicesCheck = helper.addItem(
			wx.CheckBox(self, label=_("Include the other output devices in the volume ring")),
		)
		self.devicesCheck.SetValue(bool(confValue("includeOtherDevices", True)))
		self.soundsFollowCheck = helper.addItem(
			wx.CheckBox(self, label=_("NVDA sounds follow the NVDA speech volume (NVDA's own setting)")),
		)
		try:
			follows = bool(config.conf["audio"]["soundVolumeFollowsVoice"])
		except Exception:
			follows = False
		self.soundsFollowCheck.SetValue(follows)
		self.hintCheck = helper.addItem(
			wx.CheckBox(self, label=_("Explain the keys again at the next NVDA start")),
		)
		# The hint is on by default, so an unset setting has to show as on.
		self.hintCheck.SetValue(bool(confValue("showStartupHint", True)))
		helper.addItem(
			wx.StaticText(
				self,
				label=_(
					"Default keys: NVDA plus shift plus the volume keys for the computer volume. "
					"NVDA plus Windows plus left and right to choose a volume, up and down to change it, "
					"and M to mute it. Every key can be changed in NVDA menu, Preferences, Input gestures.",
				),
			),
		)
		helper.addItem(
			wx.StaticText(
				self,
				label=_("Installed version: %s") % self._version,
			),
		)
		self.checkButton = helper.addItem(
			wx.Button(self, label=_("Check for updates now")),
		)
		self.checkButton.Bind(wx.EVT_BUTTON, self._onCheckForUpdates)
		self.installButton = helper.addItem(
			wx.Button(self, label=_("Download and install the new version")),
		)
		self.installButton.Bind(wx.EVT_BUTTON, self._onInstall)
		self.installButton.Disable()
		self.updateStatus = helper.addItem(wx.StaticText(self, label=""))

	# Updates.

	def _setStatus(self, text):
		"""Show the update status, and say it: a label is silent until it is read."""
		try:
			self.updateStatus.SetLabel(text)
		except Exception:
			log.debugWarning("Volume Adjust: could not show the update status", exc_info=True)
		try:
			if text:
				ui.message(text)
		except Exception:
			log.debugWarning("Volume Adjust: could not speak the update status", exc_info=True)

	def _onCheckForUpdates(self, evt):
		self._setStatus(_("Checking for a new version..."))

		def work():
			try:
				return updater.checkWithResult(self._version)
			except Exception:
				log.error("Volume Adjust: the update check failed", exc_info=True)
				return ("error", None)

		updater.inBackground(work, done=self._checked, scheduler=wx.CallAfter)

	def _checked(self, result):
		"""Say what the check found, and say plainly when it found nothing out."""
		if isinstance(result, tuple) and len(result) == 2:
			status, info = result
		else:
			# No answer at all is not the same as "nothing new".
			status, info = ("error", None)
		if status == "error":
			self._updateInfo = None
			self.installButton.Disable()
			self._setStatus(
				_("The update could not be checked. Nothing was changed. Try again later."),
			)
			return
		if status == "none" or info is None:
			self._updateInfo = None
			self.installButton.Disable()
			self._setStatus(_("You have the newest version, %s.") % self._version)
			return
		self._updateInfo = info
		self.installButton.Enable()
		self._setStatus(_("Version %s is available. You have %s.") % (info.version, self._version))

	def _onInstall(self, evt):
		info = self._updateInfo
		if info is None:
			return
		self._setStatus(_("Downloading version %s...") % info.version)
		self.installButton.Disable()
		updater.inBackground(lambda: updater.download(info), done=self._downloaded, scheduler=wx.CallAfter)

	def _downloaded(self, path):
		if not path:
			self._setStatus(
				_(
					"The update could not be downloaded, or it did not match its published SHA-256. "
					"Nothing was installed.",
				),
			)
			self.installButton.Enable()
			return
		self._setStatus(_("Downloaded and checked. Opening the installer now."))
		try:
			os.startfile(path)
		except Exception:
			log.error("Volume Adjust: could not open the downloaded add-on", exc_info=True)
			self._setStatus(_("The update was saved but could not be opened. The NVDA log has the path."))

	def onSave(self):
		try:
			section = config.conf[SECTION]
			section["volumeStep"] = int(self.stepSpin.GetValue())
			section["includeApp"] = bool(self.appCheck.GetValue())
			section["includeMic"] = bool(self.micCheck.GetValue())
			section["includeOtherDevices"] = bool(self.devicesCheck.GetValue())
			section["showStartupHint"] = bool(self.hintCheck.GetValue())
		except Exception:
			log.error("Volume Adjust: could not save the settings", exc_info=True)
		try:
			# This is NVDA's own setting, not a second copy of it.
			config.conf["audio"]["soundVolumeFollowsVoice"] = bool(self.soundsFollowCheck.GetValue())
		except Exception:
			log.error("Volume Adjust: could not save the NVDA sounds setting", exc_info=True)
