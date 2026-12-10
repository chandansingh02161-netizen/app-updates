# Windows Voice Router: what NVDA sees in the app in front.
# A part of the Windows Voice Router NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""A report the user can read out when asking for help.

It answers the question that decides how much this add-on has to do: does the
app in front say which language its text is in, or does it say nothing?
"""

import logHandler
import ui

from . import detector, voices

log = logHandler.log


def _focused():
	try:
		import api

		return api.getForegroundObject()
	except Exception:
		log.debugWarning("Windows Voice Router: could not read the app in front", exc_info=True)
		return None


def _appName(obj):
	if obj is None:
		return None
	try:
		appModule = obj.appModule
	except Exception:
		appModule = None
	if appModule is None:
		return None
	try:
		return appModule.appName
	except Exception:
		return None


def reportLines():
	"""The report, one line at a time."""
	obj = _focused()
	lines = []
	lines.append(_("App: %s") % (_appName(obj) or _("unknown")))
	language = None
	if obj is not None:
		try:
			language = obj.language
		except Exception:
			language = None
	lines.append(_("Language the app gives: %s") % (language or _("none")))
	name = None
	if obj is not None:
		try:
			name = obj.name
		except Exception:
			name = None
	if name:
		script = detector.dominantScript(name)
		detected = detector.languageForScript(script) if script else None
		lines.append(_("Script of its name: %s") % (script or _("no letters")))
		if detected:
			lines.append(_("That would be read in: %s") % detected)
	lines.append(_("NVDA's own voice language: %s") % (voices.defaultLanguage() or _("unknown")))
	lines.append(
		_("Hindi voice: %s")
		% (_("yes") if voices.supportsLanguage("hi") else _("not available")),
	)
	lines.append(
		_("English voice: %s")
		% (_("yes") if voices.supportsLanguage("en") else _("not available")),
	)
	try:
		import config

		switching = bool(config.conf["speech"]["autoLanguageSwitching"])
	except Exception:
		switching = None
	lines.append(
		_("NVDA's automatic language switching: %s")
		% (_("unknown") if switching is None else (_("on") if switching else _("off"))),
	)
	return lines


def speak():
	"""Speak the report and write it to the log."""
	try:
		lines = reportLines()
	except Exception:
		log.error("Windows Voice Router: the diagnostic failed", exc_info=True)
		ui.message(_("The language report failed. The NVDA log has the details."))
		return
	text = ". ".join(lines)
	log.info("Windows Voice Router diagnostic: %s" % text)
	ui.message(text)
