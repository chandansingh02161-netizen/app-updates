# Multi Voice Router: the add-on side.
# A part of the Multi Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""The menu items, the settings page and the language filter.

Three things live here.

The filter reads the language of every piece of speech from the letters it is
written in, and puts one language command in front of each change, so the
synthesizer below knows which language it is being asked to read. It adds
nothing else and never touches a sequence it cannot read: on any error the
speech is passed on exactly as it came.

The settings page holds a row for each language (its synthesizer, its voice,
and its own rate, pitch and volume when they differ from NVDA's), and the
switches that decide how eagerly a change of script becomes a change of voice.

The speaking itself happens in the synthesizer driver this add-on installs,
synthDrivers/multiVoiceRouter.py.
"""

import os

import addonHandler

addonHandler.initTranslation()

import config
import core
import globalPluginHandler
import gui
import logHandler
import synthDriverHandler
import ui
from gui import guiHelper
from gui.settingsDialogs import NVDASettingsDialog, SettingsPanel
from synthDrivers.multiVoiceRouter import (
	DRIVER_NAME,
	FOLLOW_NVDA,
	confValue,
	parseChoice,
	setConfValue,
	synthEntries,
	voiceEntries,
)
import wx

from . import detect
from . import updater

log = logHandler.log

VERSION = "2.0.2"

#: The user's WhatsApp group, opened only when he activates the menu item.
WA_LINK = "https://chat.whatsapp.com/HrmfljANpbkFkM7K66bY4N?s=cl&p=a&iam=2"

#: The languages this version separates, with the name each is shown under.
LANGUAGES = (("hi", _("Hindi")), ("en", _("English")))

#: Seconds after NVDA starts before the checks run.
STARTUP_CHECK_DELAY = 4000

#: The update check runs later, in a worker thread, and only once a day.
UPDATE_CHECK_DELAY = 25000

#: How the numbers switch is worded, in the order the choice control lists them.
NUMBER_CHOICES = (
	("surrounding", _("Read them in the language around them")),
	("hi", _("Read them in Hindi")),
	("en", _("Read them in English")),
)


def autoLanguageSwitching():
	"""Whether NVDA tells a synthesizer what language the text is in.

	Without this setting NVDA removes the language from the speech before the
	synthesizer sees it, so neither the filter nor the synthesizer can tell
	Hindi from English.
	"""
	try:
		return bool(config.conf["speech"]["autoLanguageSwitching"])
	except Exception:
		return True


def routerOptions():
	"""The detection rules, as the settings page left them."""
	return detect.Options(
		wordBoundary=bool(confValue("wordBoundary", True)),
		minDevanagari=int(confValue("minDevanagari", 1)),
		minLatinLetters=int(confValue("minLatinLetters", 4)),
		numbers=confValue("numbers", "surrounding"),
	)


def speechFilter():
	"""NVDA's speech filter extension point, or None when it is not there."""
	try:
		from speech.extensions import filter_speechSequence

		return filter_speechSequence
	except Exception:
		return None


class MultiVoiceRouterPanel(SettingsPanel):
	title = _("Multi Voice Router")
	panelDescription = _("Choose which synthesizer reads each language, and how eagerly it changes.")

	def makeSettings(self, sizer):
		helper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		helper.addItem(
			wx.StaticText(
				self,
				label=_(
					"English can come from one synthesizer and Hindi from another. Each change of "
					"language costs a short pause, about a second with SAPI 5 voices, because the other "
					"synthesizer has to start.",
				),
			),
		)
		self.routingControl = helper.addItem(
			wx.CheckBox(self, label=_("Route each language to its own synthesizer")),
		)
		self.routingControl.SetValue(bool(confValue("routing", True)))
		self.wordBoundaryControl = helper.addItem(
			wx.CheckBox(self, label=_("Change the voice only at the end of a word")),
		)
		self.wordBoundaryControl.SetValue(bool(confValue("wordBoundary", True)))
		self.minDevanagariControl = helper.addLabeledControl(
			_("Shortest run of Devanagari letters read as Hindi"),
			wx.SpinCtrl,
			min=1,
			max=10,
			initial=max(1, min(10, int(confValue("minDevanagari", 1)))),
		)
		self.minLatinLettersControl = helper.addLabeledControl(
			_("Shortest run of Latin letters read as English inside Hindi"),
			wx.SpinCtrl,
			min=1,
			max=10,
			initial=max(1, min(10, int(confValue("minLatinLetters", 4)))),
		)
		self.numbersControl = helper.addLabeledControl(
			_("Numbers"),
			wx.Choice,
			choices=[label for _value, label in NUMBER_CHOICES],
		)
		self._selectChoice(self.numbersControl, [value for value, _label in NUMBER_CHOICES], confValue("numbers", "surrounding"))
		self.synthChoices = {}
		self.voiceChoices = {}
		self.voices = {}
		self.filled = {}
		self.savedVoice = {}
		self.followControls = {}
		self.levelControls = {}
		self.punctuationControls = {}
		self.synths = synthEntries()
		synthLabels = [_("Not set, read by eSpeak NG")] + [label for _name, label in self.synths]
		for language, name in LANGUAGES:
			helper.addItem(wx.StaticText(self, label=name))
			synthName, voiceId = parseChoice(confValue("voice_%s" % language, ""))
			synthControl = helper.addLabeledControl(
				_("Synthesizer for %s") % name,
				wx.Choice,
				choices=synthLabels,
			)
			synthControl.SetSelection(self._synthIndex(synthName))
			voiceControl = helper.addLabeledControl(
				_("Voice for %s") % name,
				wx.Choice,
				choices=[_("Default voice")],
			)
			self.synthChoices[language] = synthControl
			self.voiceChoices[language] = voiceControl
			self.filled[language] = False
			self.savedVoice[language] = voiceId
			try:
				synthControl.Bind(wx.EVT_CHOICE, lambda evt, lang=language: self._synthesizerChanged(lang))
			except Exception:
				log.debugWarning("Multi Voice Router: could not follow the synthesizer choice", exc_info=True)
			# The voices are listed when the row is first reached, not when the
			# page opens: starting a heavy synthesizer on NVDA's interface
			# thread would freeze the dialog, or throw its own window on top of
			# this one, for a list the user may never look at.
			try:
				voiceControl.Bind(wx.EVT_SET_FOCUS, lambda evt, lang=language: self._fillVoicesIfNeeded(lang))
			except Exception:
				log.debugWarning("Multi Voice Router: could not follow the voice row", exc_info=True)
			follow = helper.addItem(
				wx.CheckBox(self, label=_("Use NVDA's own rate, pitch and volume for %s") % name),
			)
			follow.SetValue(self._follows(language))
			self.followControls[language] = follow
			controls = {}
			for setting, label in (
				("rate", _("Rate for %s")),
				("pitch", _("Pitch for %s")),
				("volume", _("Volume for %s")),
			):
				value = int(confValue("%s_%s" % (setting, language), FOLLOW_NVDA))
				if value < 0:
					value = 50
				controls[setting] = helper.addLabeledControl(
					label % name,
					wx.SpinCtrl,
					min=0,
					max=100,
					initial=max(0, min(100, value)),
				)
			self.levelControls[language] = controls
			try:
				follow.Bind(wx.EVT_CHECKBOX, lambda evt, lang=language: self._syncLevels(lang))
			except Exception:
				log.debugWarning("Multi Voice Router: could not follow the level switch", exc_info=True)
			self._syncLevels(language)
			punctuation = helper.addLabeledControl(
				_("Punctuation for %s, comes in version 2.1") % name,
				wx.Choice,
				choices=[_("Not yet available")],
			)
			self.punctuationControls[language] = punctuation
			try:
				punctuation.Disable()
			except Exception:
				pass
		helper.addItem(
			wx.StaticText(
				self,
				label=_(
					"NVDA's own Automatic language switching setting, in Speech, must be on. Without it "
					"NVDA does not tell a synthesizer what language the text is in, and this one reads "
					"everything with the default language's synthesizer.",
				),
			),
		)
		helper.addItem(
			wx.StaticText(
				self,
				label=_(
					"If your voice ever disappears, NVDA plus Control plus S, or the Synthesizer list in "
					"NVDA's Speech settings, puts it back: choose eSpeak NG there. This add-on changes no "
					"other synthesizer's saved settings.",
				),
			),
		)
		helper.addItem(wx.StaticText(self, label=_("Updates")))
		self.checkButton = helper.addItem(wx.Button(self, label=_("Check for updates now")))
		self.checkButton.Bind(wx.EVT_BUTTON, self._onCheckForUpdates)
		self.installButton = helper.addItem(
			wx.Button(self, label=_("Download and install the new version")),
		)
		self.installButton.Bind(wx.EVT_BUTTON, self._onInstall)
		self.installButton.Disable()
		self.updateStatus = helper.addItem(
			wx.StaticText(self, label=_("Installed version %s.") % VERSION),
		)

	# Updates.

	def _setStatus(self, text):
		"""Show the update status, and say it: a label is silent until it is read."""
		try:
			self.updateStatus.SetLabel(text)
		except Exception:
			log.debugWarning("Multi Voice Router: could not show the update status", exc_info=True)
		try:
			if text:
				ui.message(text)
		except Exception:
			log.debugWarning("Multi Voice Router: could not speak the update status", exc_info=True)

	def _onCheckForUpdates(self, evt):
		self._setStatus(_("Checking for a new version..."))

		def work():
			try:
				return updater.checkWithResult(VERSION)
			except Exception:
				log.error("Multi Voice Router: the update check failed", exc_info=True)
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
			self._setStatus(_("You have the newest version, %s.") % VERSION)
			return
		self._updateInfo = info
		self.installButton.Enable()
		self._setStatus(_("Version %s is available. You have %s.") % (info.version, VERSION))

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
			log.error("Multi Voice Router: could not open the downloaded add-on", exc_info=True)
			self._setStatus(_("The update was saved but could not be opened. The NVDA log has the path."))

	# The lists.

	def _selectChoice(self, control, values, current):
		try:
			control.SetSelection(max(0, values.index(current)))
		except Exception:
			try:
				control.SetSelection(0)
			except Exception:
				pass

	def _synthIndex(self, synthName):
		for index, (name, _label) in enumerate(self.synths):
			if name == synthName:
				return index + 1
		return 0

	def _selectedSynth(self, language):
		control = self.synthChoices.get(language)
		if control is None:
			return None
		index = max(0, control.GetSelection())
		if index <= 0 or index > len(self.synths):
			return None
		return self.synths[index - 1][0]

	def _follows(self, language):
		return int(confValue("rate_%s" % language, FOLLOW_NVDA)) < 0

	def _syncLevels(self, language):
		"""The level controls mean nothing while NVDA's own values are used."""
		follow = self.followControls.get(language)
		controls = self.levelControls.get(language) or {}
		if follow is None:
			return
		try:
			useOwn = not follow.GetValue()
		except Exception:
			return
		for control in controls.values():
			try:
				control.Enable(useOwn)
			except Exception:
				pass

	def _synthesizerChanged(self, language):
		"""The user picked a different synthesizer, so its voices have to be listed."""
		self.filled[language] = False
		self.savedVoice[language] = None
		self._fillVoicesIfNeeded(language)

	def _fillVoicesIfNeeded(self, language):
		if self.filled.get(language):
			return
		self._fillVoices(language, self.savedVoice.get(language))

	def _fillVoices(self, language, keepVoiceId):
		"""List the voices of the chosen synthesizer, and of no other.

		Only that one synthesizer is started, and only when it is chosen here or
		was already chosen when the page opened.
		"""
		control = self.voiceChoices.get(language)
		if control is None:
			return
		synthName = self._selectedSynth(language)
		entries = voiceEntries(synthName) if synthName else []
		self.filled[language] = True
		self.voices[language] = entries
		labels = [_("Default voice")] + [label for _voiceId, label in entries]
		try:
			control.Set(labels)
			selection = 0
			if keepVoiceId:
				for index, (voiceId, _label) in enumerate(entries):
					if voiceId == keepVoiceId:
						selection = index + 1
						break
			control.SetSelection(selection)
		except Exception:
			log.debugWarning("Multi Voice Router: could not list the voices of %s" % synthName, exc_info=True)

	def _valueOf(self, name, default):
		"""A control's value, or the default when the page has no such control."""
		control = getattr(self, name, None)
		if control is None:
			return default
		try:
			return control.GetValue()
		except Exception:
			return default

	def onSave(self):
		setConfValue("routing", bool(self._valueOf("routingControl", confValue("routing", True))))
		setConfValue("wordBoundary", bool(self._valueOf("wordBoundaryControl", confValue("wordBoundary", True))))
		try:
			setConfValue(
				"minDevanagari",
				max(1, min(10, int(self._valueOf("minDevanagariControl", confValue("minDevanagari", 1))))),
			)
		except Exception:
			log.debugWarning("Multi Voice Router: could not read the shortest Devanagari run", exc_info=True)
		try:
			setConfValue(
				"minLatinLetters",
				max(1, min(10, int(self._valueOf("minLatinLettersControl", confValue("minLatinLetters", 4))))),
			)
		except Exception:
			log.debugWarning("Multi Voice Router: could not read the shortest Latin run", exc_info=True)
		try:
			control = getattr(self, "numbersControl", None)
			if control is not None:
				index = max(0, control.GetSelection())
				setConfValue("numbers", NUMBER_CHOICES[min(index, len(NUMBER_CHOICES) - 1)][0])
		except Exception:
			log.debugWarning("Multi Voice Router: could not read the numbers choice", exc_info=True)
		for language, _name in LANGUAGES:
			synthName = self._selectedSynth(language)
			filled = getattr(self, "filled", None)
			value = ""
			if synthName and filled is not None and not filled.get(language):
				# The row was never reached, so no synthesizer was started and its
				# voices are unknown: keep the choice that was saved before.
				value = str(confValue("voice_%s" % language, "") or "")
			elif synthName:
				entries = self.voices.get(language) or []
				control = self.voiceChoices.get(language)
				# A Choice with nothing selected reports -1; treat it as the
				# synthesizer's own default voice.
				index = max(0, control.GetSelection()) if control is not None else 0
				voiceId = entries[index - 1][0] if 0 < index <= len(entries) else None
				value = "%s|%s" % (synthName, voiceId) if voiceId else synthName
			setConfValue("voice_%s" % language, value)
			follow = (getattr(self, "followControls", None) or {}).get(language)
			useOwn = True
			try:
				useOwn = bool(follow.GetValue()) if follow is not None else True
			except Exception:
				pass
			for setting, control in ((getattr(self, "levelControls", None) or {}).get(language) or {}).items():
				if useOwn:
					setConfValue("%s_%s" % (setting, language), FOLLOW_NVDA)
					continue
				try:
					setConfValue(
						"%s_%s" % (setting, language),
						max(0, min(100, int(control.GetValue()))),
					)
				except Exception:
					log.debugWarning("Multi Voice Router: could not read the %s level" % setting, exc_info=True)


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = _("Multi Voice Router")

	def __init__(self):
		super().__init__()
		self._menuItems = []
		self._panelClass = None
		self._handles = []
		self._filterRegistered = False
		self._registerFilter()
		self._addMenuItems()
		self._addSettingsPanel()
		self._schedule(STARTUP_CHECK_DELAY, self._startupChecks)
		self._schedule(UPDATE_CHECK_DELAY, self._startupUpdateCheck)

	def _schedule(self, delay, func, *args):
		"""A delayed call that terminate can cancel, so a disabled add-on stays quiet."""
		try:
			handle = core.callLater(delay, func, *args)
			self._handles.append(handle)
			return handle
		except Exception:
			log.debugWarning("Multi Voice Router: could not schedule a check", exc_info=True)
			return None

	def terminate(self):
		for handle in self._handles:
			try:
				handle.Stop()
			except Exception:
				pass
		self._handles = []
		self._unregisterFilter()
		self._removeMenuItems()
		self._removeSettingsPanel()
		super().terminate()

	# The language filter.

	def _registerFilter(self):
		"""Put the language commands in front of the speech NVDA is about to make."""
		extension = speechFilter()
		if extension is None:
			log.error("Multi Voice Router: this NVDA has no speech filter extension point")
			return
		try:
			extension.register(self._filterSpeech)
			self._filterRegistered = True
		except Exception:
			log.error("Multi Voice Router: could not register the language filter", exc_info=True)

	def _unregisterFilter(self):
		if not self._filterRegistered:
			return
		extension = speechFilter()
		try:
			if extension is not None:
				extension.unregister(self._filterSpeech)
		except Exception:
			log.debugWarning("Multi Voice Router: could not unregister the language filter", exc_info=True)
		self._filterRegistered = False

	def _filterSpeech(self, speechSequence):
		"""Mark each change of language, and never harm a sequence that arrives.

		Three conditions, all of which must hold: routing is on, this synthesizer
		is the one in use, and the reading raised nothing. Anything else and the
		sequence goes back exactly as it came.
		"""
		try:
			if not bool(confValue("routing", True)):
				return speechSequence
			try:
				current = synthDriverHandler.getSynth()
			except Exception:
				return speechSequence
			if current is None or getattr(current, "name", "") != DRIVER_NAME:
				return speechSequence
			return detect.insertLanguageChanges(
				speechSequence,
				routerOptions(),
				initial=confValue("defaultLanguage", "en"),
			)
		except Exception:
			log.error("Multi Voice Router: the language filter failed and passed the speech on unchanged", exc_info=True)
			return speechSequence

	# The menu and the settings page.

	def _addMenuItems(self):
		try:
			menu = gui.mainFrame.sysTrayIcon.toolsMenu
			about = menu.Append(wx.ID_ANY, _("About Multi Voice Router version %s") % VERSION)
			join = menu.Append(wx.ID_ANY, _("Multi Voice Router: Join our WhatsApp group (opens WhatsApp)"))
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onAbout, about)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._onJoin, join)
			self._menuItems = [about, join]
		except Exception:
			log.error("Multi Voice Router: could not add the menu items", exc_info=True)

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
			if MultiVoiceRouterPanel not in NVDASettingsDialog.categoryClasses:
				NVDASettingsDialog.categoryClasses.append(MultiVoiceRouterPanel)
			self._panelClass = MultiVoiceRouterPanel
		except Exception:
			log.error("Multi Voice Router: could not add the settings page", exc_info=True)

	def _removeSettingsPanel(self):
		if self._panelClass is None:
			return
		try:
			NVDASettingsDialog.categoryClasses.remove(self._panelClass)
		except Exception:
			pass
		self._panelClass = None

	def _onJoin(self, evt):
		try:
			os.startfile(WA_LINK)  # opens only when the user activates this item
		except Exception:
			log.error("Multi Voice Router: could not open WhatsApp", exc_info=True)
			ui.message(_("Could not open WhatsApp"))

	def _onAbout(self, evt):
		try:
			gui.messageBox(
				_(
					"Multi Voice Router version %s.\n\n"
					"This is a synthesizer, not a filter. It appears in NVDA's Synthesizer list as "
					"\"Multi Voice Router\", and it reads each language with the synthesizer you choose "
					"for it: English from one, Hindi from another.\n\n"
					"Choose them in NVDA menu, Preferences, Settings, Multi Voice Router. NVDA's own "
					"Automatic language switching setting, in Speech, must be on as well.\n\n"
					"Each change of language costs a pause, about a second with SAPI 5 voices, because "
					"the other synthesizer has to start.\n\n"
					"Updates: NVDA menu, Preferences, Settings, Multi Voice Router, Check for updates now. "
					"That reads a small version file, downloads the new add-on only when you ask it to, "
					"and checks it against its published SHA-256 before opening it.\n\n"
					"If your voice disappears, NVDA plus Control plus S, or the Synthesizer list in "
					"NVDA's Speech settings, puts it back: choose eSpeak NG there. No other "
					"synthesizer's saved settings are changed.\n\n"
					"Join our WhatsApp group: %s"
				)
				% (VERSION, WA_LINK),
				_("About Multi Voice Router"),
			)
		except Exception:
			log.error("Multi Voice Router: could not show the about box", exc_info=True)

	# Startup and updates.

	def _startupChecks(self):
		"""Say once, and only if this synthesizer is in use, what still needs setting up."""
		try:
			current = synthDriverHandler.getSynth()
		except Exception:
			return
		if current is None or getattr(current, "name", "") != DRIVER_NAME:
			return
		if not autoLanguageSwitching():
			self._warnOnce(
				"warnedNoLanguageSwitching",
				_(
					"Multi Voice Router needs NVDA's Automatic language switching setting turned on, in "
					"NVDA settings, Speech. Until it is on, everything is read with the default language's "
					"synthesizer.",
				),
			)
			return
		missing = [name for language, name in LANGUAGES if not str(confValue("voice_%s" % language, "") or "")]
		if not missing:
			return
		self._warnOnce(
			"warnedUnset",
			_(
				"Multi Voice Router has no synthesizer chosen for %s. Choose one in NVDA settings, "
				"Multi Voice Router, or switch back to another synthesizer.",
			)
			% ", ".join(missing),
		)

	def _warnOnce(self, key, message):
		try:
			if confValue(key, False):
				return
			setConfValue(key, True)
			ui.message(message)
		except Exception:
			log.debugWarning("Multi Voice Router: could not give the startup warning", exc_info=True)

	def _startupUpdateCheck(self):
		"""Look for a newer version once a day, without ever blocking NVDA."""
		try:
			import time

			today = time.strftime("%Y-%m-%d")
		except Exception:
			return
		if confValue("lastUpdateCheck", "") == today:
			return
		try:
			config.conf["multiVoiceRouter"]["lastUpdateCheck"] = today
		except Exception:
			log.debugWarning("Multi Voice Router: could not record the update check", exc_info=True)

		def work():
			return updater.check(VERSION)

		updater.inBackground(work, done=self._updateChecked, scheduler=core.callLater)

	def _updateChecked(self, info):
		if info is None:
			return
		if confValue("notifiedVersion", "") == info.version:
			return
		try:
			config.conf["multiVoiceRouter"]["notifiedVersion"] = info.version
		except Exception:
			log.debugWarning("Multi Voice Router: could not record the announced version", exc_info=True)
		ui.message(
			_(
				"Multi Voice Router version %s is available. You have %s. Open NVDA menu, Preferences, "
				"Settings, Multi Voice Router, and choose Check for updates now.",
			)
			% (info.version, VERSION),
		)
