# Windows Voice Router: reads text in the language it is written in.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Windows Voice Router.

Apps that say which language their text is in already work in NVDA. Most
Windows text says nothing, and is then read in whatever voice NVDA happens to
be using. This add-on works out the language from the script the text is
written in, adds the same language command NVDA would have used, and puts the
language back afterwards. Hindi and English are separated by Devanagari
against Latin letters, so no language model, no file and no network is needed.

It also gathers NVDA's own reading options into one settings page. Those
controls change NVDA's real settings, never a second copy of them.
"""

import addonHandler

addonHandler.initTranslation()

import config
import core
import globalPluginHandler
import gui
import logHandler
import ui
from speech.extensions import filter_speechSequence

from . import diagnostics, router, voices

log = logHandler.log

VERSION = "1.0.2"

#: The user's WhatsApp group, opened only when he activates the menu item.
WA_LINK = "https://chat.whatsapp.com/HrmfljANpbkFkM7K66bY4N?s=cl&p=a&iam=2"

SECTION = "windowsVoiceRouter"

CONFIG_SPEC = {
	"enabled": "boolean(default=True)",
	"fastMode": "boolean(default=False)",
	"minLetters": "integer(default=2,min=1,max=40)",
	"warnedAboutSwitching": "boolean(default=False)",
}

#: Seconds after NVDA starts before the checks run.
STARTUP_CHECK_DELAY = 4000


def confValue(key, default=None):
	try:
		return config.conf[SECTION][key]
	except Exception:
		return default


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = _("Windows Voice Router")

	def __init__(self):
		super().__init__()
		try:
			config.conf.spec[SECTION] = dict(CONFIG_SPEC)
		except Exception:
			log.error("Windows Voice Router: could not register the settings", exc_info=True)
		self._menuItems = []
		self._panelClass = None
		self._filterRegistered = False
		self._registerFilter()
		self._addMenuItems()
		self._addSettingsPanel()
		try:
			core.callLater(STARTUP_CHECK_DELAY, self._startupChecks)
		except Exception:
			log.debugWarning("Windows Voice Router: could not schedule the startup checks", exc_info=True)

	def terminate(self):
		self._unregisterFilter()
		self._removeMenuItems()
		self._removeSettingsPanel()
		super().terminate()

	# The speech filter.

	def _registerFilter(self):
		try:
			filter_speechSequence.register(self.filterSpeech)
			self._filterRegistered = True
		except Exception:
			log.error("Windows Voice Router: could not hook into speech", exc_info=True)

	def _unregisterFilter(self):
		if not self._filterRegistered:
			return
		try:
			filter_speechSequence.unregister(self.filterSpeech)
		except Exception:
			log.error("Windows Voice Router: could not unhook from speech", exc_info=True)
		self._filterRegistered = False

	def filterSpeech(self, speechSequence):
		"""Add the language of each piece of text before the synthesizer sees it."""
		try:
			return router.route(
				speechSequence,
				baseline=voices.defaultLanguage(),
				enabled=bool(confValue("enabled", True)),
				fastMode=bool(confValue("fastMode", False)),
				minLetters=int(confValue("minLetters", 2)),
			)
		except Exception:
			# Speech must never be lost because of us.
			log.error("Windows Voice Router: routing failed, speech left unchanged", exc_info=True)
			return speechSequence

	# The add-on's own surfaces.

	def _addMenuItems(self):
		try:
			import wx

			menu = gui.mainFrame.sysTrayIcon.toolsMenu
			about = menu.Append(wx.ID_ANY, _("About Windows Voice Router version %s") % VERSION)
			report = menu.Append(wx.ID_ANY, _("Windows Voice Router: report the language in the app in front"))
			join = menu.Append(wx.ID_ANY, _("Windows Voice Router: Join our WhatsApp group (opens WhatsApp)"))
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onAbout, about)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onReport, report)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onJoin, join)
			self._menuItems = [about, report, join]
		except Exception:
			log.error("Windows Voice Router: could not add the menu items", exc_info=True)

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

			from .settingsPanel import VoiceRouterPanel

			if VoiceRouterPanel not in NVDASettingsDialog.categoryClasses:
				NVDASettingsDialog.categoryClasses.append(VoiceRouterPanel)
			self._panelClass = VoiceRouterPanel
		except Exception:
			log.error("Windows Voice Router: could not add the settings page", exc_info=True)

	def _removeSettingsPanel(self):
		if self._panelClass is None:
			return
		try:
			from gui.settingsDialogs import NVDASettingsDialog

			NVDASettingsDialog.categoryClasses.remove(self._panelClass)
		except Exception:
			pass
		self._panelClass = None

	def _onReport(self, evt):
		diagnostics.speak()

	def _onJoin(self, evt):
		try:
			import os

			os.startfile(WA_LINK)  # opens only when the user activates this item
		except Exception:
			log.error("Windows Voice Router: could not open WhatsApp", exc_info=True)
			ui.message(_("Could not open WhatsApp"))

	def _onAbout(self, evt):
		hindi = _("yes") if voices.supportsLanguage("hi") else _("not available")
		try:
			gui.messageBox(
				_(
					"Windows Voice Router version %s.\n\n"
					"Text is read in the language it is written in: Hindi in Devanagari with a Hindi voice, "
					"English with an English voice, and both inside one sentence.\n\n"
					"NVDA's own automatic language switching has to be on for this to work. "
					"It is the first setting in this add-on's settings page.\n\n"
					"Reading options, the voice each language will use, and a language report are in "
					"NVDA menu, Preferences, Settings, Windows Voice Router. "
					"The report is also in NVDA menu, Tools.\n\n"
					"Hindi voice on this machine: %s.\n\n"
					"When something goes wrong, NVDA menu, Tools, View log shows the details.\n\n"
					"Join our WhatsApp group: %s"
				)
				% (VERSION, hindi, WA_LINK),
				_("About Windows Voice Router"),
			)
		except Exception:
			log.error("Windows Voice Router: could not show the about box", exc_info=True)

	# Startup.

	def _startupChecks(self):
		self._warnAboutSwitching()

	def _warnAboutSwitching(self):
		"""Say once if NVDA would throw our language commands away."""
		try:
			switching = bool(config.conf["speech"]["autoLanguageSwitching"])
		except Exception:
			return
		if switching:
			return
		if confValue("warnedAboutSwitching", False):
			return
		try:
			config.conf[SECTION]["warnedAboutSwitching"] = True
		except Exception:
			pass
		ui.message(
			_(
				"Windows Voice Router: NVDA's automatic language switching is off, so the voice cannot change. "
				"Turn it on in NVDA settings, Speech, or in this add-on's settings page.",
			),
		)
