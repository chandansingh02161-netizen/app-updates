# Volume Adjust: the ring of volumes.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""The ring: an ordered list of volumes that the arrow keys move through.

The list is rebuilt as it is used, so a device that was plugged in, an app
that started playing sound or a default device that changed is picked up
without restarting NVDA. The entry that was selected is remembered by name,
so it stays selected when the list around it changes.
"""

import time

import logHandler

log = logHandler.log

#: How long a built list is trusted before it is rebuilt, in seconds.
CACHE_SECONDS = 1.0


#: The key of the last row in the ring, which mutes the computer itself.
MUTE_ROW_KEY = "mute"


class MuteRow:
	"""The last row of the ring: the switch that silences the whole computer.

	It is a row rather than a volume because it has no level to move: it is on or
	off. It mutes the computer's own output, which is what silences NVDA as
	well, so the voice has to say what happened before the sound goes.
	"""

	isMuteRow = True
	key = MUTE_ROW_KEY

	def __init__(self, system):
		self._system = system

	def label(self):
		return _("Mute")

	def level(self):
		try:
			return self._system.level()
		except Exception:
			return None

	def muted(self):
		try:
			return self._system.muted()
		except Exception:
			return None

	def setMuted(self, value):
		try:
			return self._system.setMuted(value)
		except Exception:
			return False

	def setLevel(self, value):
		return False

	def describe(self):
		"""What is said when this row is reached, and after it is toggled."""
		muted = self.muted()
		if muted is None:
			return _("Mute is not available")
		if muted:
			return _("Mute, muted")
		return _("Mute, not muted")


def describe(target, level=None, muted=None):
	"""The spoken description of one target."""
	if getattr(target, "isMuteRow", False) and level is None and muted is None:
		return target.describe()
	label = target.label()
	if level is None:
		level = target.level()
	if muted is None:
		muted = target.muted()
	if level is None:
		return _("%s is not available") % label
	if muted:
		return _("%s muted, %d percent") % (label, level)
	return _("%s %d percent") % (label, level)


class Ring:
	"""The volumes, the selected one, and the moves between them."""

	def __init__(self, builder, stepProvider=None, clock=time.monotonic, cacheSeconds=CACHE_SECONDS):
		self._builder = builder
		self._stepProvider = stepProvider or (lambda: 5)
		self._clock = clock
		self._cacheSeconds = cacheSeconds
		self._targets = None
		self._builtAt = 0.0
		self._key = None
		self._index = 0
		self._moved = False
		# The name of the row last selected, so a row that disappears can be
		# named when the user is told it is gone.
		self._lastLabel = None
		self._lastTarget = None
		# What changed under the user, said once, before the row in front.
		self._notice = None

	def _select(self, target):
		self._key = target.key
		self._lastTarget = target
		try:
			self._lastLabel = target.label()
		except Exception:
			self._lastLabel = None

	def _targetName(self, target):
		"""The device name a row speaks, or None when it has none."""
		if target is None:
			return None
		getter = getattr(target, "deviceName", None)
		if getter is None:
			return None
		try:
			return getter()
		except Exception:
			return None

	def _lostNotice(self, target):
		"""What to say about the row that has gone."""
		if getattr(target, "key", "") == "system":
			# A device that has just become the default stops being a row of its
			# own, and the computer volume row is that device now. Saying it is
			# "no longer available" would be true of the row and wrong about the
			# device, which is still there and still playing.
			name = self._targetName(target)
			if name and name == self._targetName(self._lastTarget):
				return _("%s is now the computer volume") % name
		if self._lastLabel:
			return _("%s is no longer available") % self._lastLabel
		return _("The volume you were on is no longer available")

	def takeNotice(self):
		"""What changed under the user, said once, or None."""
		notice = self._notice
		self._notice = None
		return notice

	def _rebuild(self, force=False):
		now = self._clock()
		if not force and self._targets is not None and (now - self._builtAt) < self._cacheSeconds:
			return
		try:
			targets = list(self._builder())
		except Exception:
			log.error("Volume Adjust: could not build the list of volumes", exc_info=True)
			targets = []
		self._targets = targets
		self._builtAt = now
		index = 0
		lost = False
		if self._key is not None:
			for position, target in enumerate(targets):
				if target.key == self._key:
					index = position
					break
			else:
				lost = True
		if lost:
			# A device was unplugged, the default device changed, or the app
			# stopped playing. Nothing is changed on the next press: the user is
			# told what went, and where the ring is now.
			self._notice = self._lostNotice(targets[0] if targets else None)
			self._moved = False
			# The old key is dropped here, or every later rebuild would report
			# the same row lost again and the arrows would never move again.
			self._key = targets[0].key if targets else None
		self._index = index

	def targets(self):
		self._rebuild()
		return list(self._targets or ())

	def current(self):
		"""The selected target, or None when there is nothing to control."""
		self._rebuild()
		if not self._targets:
			return None
		if self._index >= len(self._targets):
			self._index = 0
		target = self._targets[self._index]
		self._select(target)
		return target

	def next(self):
		return self._move(1)

	def previous(self):
		return self._move(-1)

	def _move(self, delta):
		self._rebuild(force=True)
		if not self._targets:
			return None
		if not self._moved:
			# The first press of either arrow announces the volume that is
			# already selected, instead of jumping past it before the user
			# has heard what the ring holds.
			self._moved = True
			target = self._targets[self._index]
			self._key = target.key
			return target
		self._index = (self._index + delta) % len(self._targets)
		target = self._targets[self._index]
		self._select(target)
		return target

	def step(self):
		try:
			value = int(self._stepProvider())
		except Exception:
			value = 5
		return max(1, min(100, value))

	def change(self, direction):
		"""Move the selected volume up (1) or down (-1).

		Returns the target and the text to speak, which is built from the value
		read back after the change and never from the value that was asked for.
		"""
		target = self.current()
		notice = self.takeNotice()
		if target is None:
			return None, _("There is no volume to change")
		if notice:
			# The row the user was on has gone. Turning up whatever took its
			# place would change a volume nobody asked for, so this press only
			# says what went and what is in front now.
			return target, notice + " " + describe(target)
		if getattr(target, "isMuteRow", False):
			# A switch has nothing to move; Enter toggles it. Said before the
			# level is read, so the row explains itself even when the volume
			# behind it cannot be read.
			return target, _("Mute is a switch. Press Enter to mute or unmute it.")
		level = target.level()
		if level is None:
			return target, _("%s is not available") % target.label()
		step = self.step() * direction
		wanted = max(0, min(100, level + step))
		changed = target.setLevel(wanted)
		readBack = target.level()
		if readBack is None:
			readBack = wanted if changed else level
		return target, describe(target, level=readBack)

	def toggleMute(self):
		"""Work out what a mute toggle should do, without doing any of it.

		Returns the target, the text to speak and whether it is going mute. The
		caller applies the change, because a mute has to be heard first: the
		computer's mute silences NVDA too, so muting before the voice has said
		so would leave the user in silence with no confirmation.
		"""
		target = self.current()
		notice = self.takeNotice()
		if target is None:
			return None, _("There is no volume to mute"), None
		if notice:
			return target, notice + " " + describe(target), None
		muted = target.muted()
		if muted is None:
			return target, _("%s cannot be muted") % target.label(), None
		goingMute = not muted
		if goingMute:
			return target, _("Muted. Press Enter to unmute."), True
		return target, _("Unmuted."), False
