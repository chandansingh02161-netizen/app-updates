# Windows Voice Router: the settings page.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""One page for the reading options.

Every control here except the first four changes an NVDA setting, not a copy
of it, so this page and NVDA's own speech settings can never disagree.
"""

import config
import logHandler
import wx
from gui import guiHelper, nvdaControls
# NVDA's settings classes live in gui.settingsDialogs, plural.
from gui.settingsDialogs import SettingsPanel

from . import diagnostics, voices

log = logHandler.log

SECTION = "windowsVoiceRouter"

#: The symbol levels NVDA understands, as characterProcessing.SymbolLevel.
SYMBOL_LEVELS = (
	(0, _("none")),
	(100, _("some")),
	(200, _("most")),
	(300, _("all")),
)


def _confValue(key, default=None):
	try:
		return config.conf[SECTION][key]
	except Exception:
		return default


def _statusText():
	"""What the machine can actually do, in one line."""
	try:
		default = voices.defaultLanguage() or _("unknown")
		hindi = voices.voicesForLanguage("hi")
		english = voices.voicesForLanguage("en")
		hindiText = (_("yes, %s") % hindi[0]) if hindi else _("not available")
		englishText = (_("yes, %s") % english[0]) if english else _("not available")
		return _("Voice now: %s. Hindi voice: %s. English voice: %s.") % (default, hindiText, englishText)
	except Exception:
		log.debugWarning("Windows Voice Router: could not describe the voices", exc_info=True)
		return _("The voices could not be read.")


class VoiceRouterPanel(SettingsPanel):
	title = _("Windows Voice Router")
	panelDescription = _("Settings for reading text in the language it is written in.")

	def makeSettings(self, sizer):
		helper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		self.enabledCheck = helper.addItem(
			wx.CheckBox(self, label=_("Read each piece of text in the language it is written in")),
		)
		self.enabledCheck.SetValue(bool(_confValue("enabled", True)))
		self.switchingCheck = helper.addItem(
			wx.CheckBox(self, label=_("NVDA's automatic language switching, which this add-on needs")),
		)
		try:
			switching = bool(config.conf["speech"]["autoLanguageSwitching"])
		except Exception:
			switching = True
		self.switchingCheck.SetValue(switching)
		self.fastCheck = helper.addItem(
			wx.CheckBox(self, label=_("Fast mode: do not check very short text")),
		)
		self.fastCheck.SetValue(bool(_confValue("fastMode", False)))
		try:
			initialLetters = int(_confValue("minLetters", 2))
		except Exception:
			initialLetters = 2
		self.minLettersSpin = helper.addLabeledControl(
			_("Shortest text to check in fast mode, in letters"),
			nvdaControls.SelectOnFocusSpinCtrl,
			min=1,
			max=40,
			initial=max(1, min(40, initialLetters)),
		)
		helper.addItem(wx.StaticText(self, label=_("Reading options, taken from NVDA itself:")))
		labels = [name for _value, name in SYMBOL_LEVELS]
		self.symbolChoice = helper.addLabeledControl(_("Symbol level"), wx.Choice, choices=labels)
		try:
			current = int(config.conf["speech"]["symbolLevel"])
		except Exception:
			current = 100
		selection = 0
		for index, (value, _name) in enumerate(SYMBOL_LEVELS):
			if value == current:
				selection = index
		self.symbolChoice.SetSelection(selection)
		self.cldrCheck = helper.addItem(
			wx.CheckBox(self, label=_("Report emojis and other characters from the Unicode database")),
		)
		self.cldrCheck.SetValue(self._cldrOn())
		self.reportLanguageCheck = helper.addItem(
			wx.CheckBox(self, label=_("Announce the language when it changes")),
		)
		try:
			reportLanguage = bool(config.conf["speech"]["reportLanguage"])
		except Exception:
			reportLanguage = False
		self.reportLanguageCheck.SetValue(reportLanguage)
		helper.addItem(wx.StaticText(self, label=_statusText()))
		reportButton = helper.addItem(
			wx.Button(self, label=_("Report the language in the app in front")),
		)
		reportButton.Bind(wx.EVT_BUTTON, self._onReport)

	def _cldrOn(self):
		try:
			return "cldr" in list(config.conf["speech"]["symbolDictionaries"])
		except Exception:
			return False

	def _onReport(self, evt):
		diagnostics.speak()

	def onSave(self):
		try:
			section = config.conf[SECTION]
			section["enabled"] = bool(self.enabledCheck.GetValue())
			section["fastMode"] = bool(self.fastCheck.GetValue())
			section["minLetters"] = int(self.minLettersSpin.GetValue())
		except Exception:
			log.error("Windows Voice Router: could not save its own settings", exc_info=True)
		try:
			config.conf["speech"]["autoLanguageSwitching"] = bool(self.switchingCheck.GetValue())
			config.conf["speech"]["reportLanguage"] = bool(self.reportLanguageCheck.GetValue())
			# A Choice with nothing selected reports -1, which would quietly save
			# the last level in the list. Keep it at the first instead.
			index = max(0, self.symbolChoice.GetSelection())
			config.conf["speech"]["symbolLevel"] = SYMBOL_LEVELS[index][0]
		except Exception:
			log.error("Windows Voice Router: could not save NVDA's speech settings", exc_info=True)
		try:
			self._saveCldr(bool(self.cldrCheck.GetValue()))
		except Exception:
			log.error("Windows Voice Router: could not save the emoji setting", exc_info=True)

	def _saveCldr(self, wanted):
		"""Turn the Unicode character dictionary on or off, the way NVDA does."""
		import characterProcessing

		dictionaries = list(config.conf["speech"]["symbolDictionaries"])
		if wanted and "cldr" not in dictionaries:
			dictionaries.append("cldr")
		elif not wanted and "cldr" in dictionaries:
			dictionaries.remove("cldr")
		else:
			return
		config.conf["speech"]["symbolDictionaries"] = dictionaries
		characterProcessing.clearSpeechSymbols()
