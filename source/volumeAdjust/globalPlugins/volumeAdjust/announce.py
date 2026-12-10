# Volume Adjust: speaking the result of a press.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""Speaking the result of a press without flooding the voice.

Holding a volume key makes NVDA run the same script many times a second. The
volume has to follow every one of those presses, but the voice must not be
flooded, so a message that arrives too soon replaces the pending one and the
newest value is spoken a moment later.
"""

import time


class Announcer:
	def __init__(self, speak, scheduler=None, clock=time.monotonic, minInterval=0.06):
		self._speak = speak
		self._scheduler = scheduler
		self._clock = clock
		self._minInterval = minInterval
		self._lastSpoken = None
		self._pending = None
		self._scheduled = False

	def announce(self, text):
		"""Speak a message, or hold it back if one was just spoken."""
		if not text:
			return
		now = self._clock()
		if self._lastSpoken is None or (now - self._lastSpoken) >= self._minInterval:
			self._lastSpoken = now
			self._pending = None
			self._speak(text)
			return
		self._pending = text
		if self._scheduled or self._scheduler is None:
			return
		self._scheduled = True
		try:
			self._scheduler(max(1, int(self._minInterval * 1000)), self._flush)
		except Exception:
			self._scheduled = False
			self._pending = None

	def sayNow(self, text):
		"""Speak a message at once, dropping anything held back.

		Needed where the message has to be heard before the change it describes:
		muting the speech volume while a message sits in the queue would silence
		that very message, and the user would mute himself with no confirmation
		and no way to hear the way back.
		"""
		if not text:
			return
		self._pending = None
		self._lastSpoken = self._clock()
		self._speak(text)

	def _flush(self):
		self._scheduled = False
		text = self._pending
		self._pending = None
		if text:
			self._lastSpoken = self._clock()
			self._speak(text)
