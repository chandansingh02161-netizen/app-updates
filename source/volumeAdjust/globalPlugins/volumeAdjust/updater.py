# Volume Adjust: checking for a newer version.
# A part of the Volume Adjust NVDA add-on.
# This file is covered by the GNU General Public License, version 2 or later.
# See the file LICENCE.txt for the full text.

"""The update check, done the same way as the other apps.

One small JSON file in the public app-updates repository carries the newest
version, the address of the add-on file, its SHA-256 and its size, in the same
shape the Android apps use. Nothing here runs on NVDA's main thread for longer
than reading a cached string: the network and the hashing happen in a worker
thread, and every failure ends in "no update", never in an error the user sees.
"""

import hashlib
import json
import os
import tempfile
import threading
import urllib.request

import logHandler

log = logHandler.log

#: Where the manifest lives. The second address is a mirror, used when GitHub
#: itself cannot be reached, the same way the Android apps fall back.
MANIFEST_URLS = (
	"https://raw.githubusercontent.com/chandansingh02161-netizen/app-updates/main/updates/volume-adjust.json",
	"https://cdn.jsdelivr.net/gh/chandansingh02161-netizen/app-updates@main/updates/volume-adjust.json",
)

#: Seconds to wait for the network before giving up on this check.
TIMEOUT = 10

#: A check is made at most this often by the automatic check at startup.
CHECK_EVERY_HOURS = 24


def versionTuple(text):
	"""1.2.3 and 1.2 become (1, 2, 3) and (1, 2); anything else becomes ()."""
	parts = []
	for piece in str(text or "").strip().split("."):
		try:
			parts.append(int(piece))
		except Exception:
			return ()
	return tuple(parts)


def isNewer(current, candidate):
	"""Whether candidate is a later version than current."""
	new = versionTuple(candidate)
	old = versionTuple(current)
	if not new:
		return False
	if not old:
		return True
	length = max(len(new), len(old))
	return new + (0,) * (length - len(new)) > old + (0,) * (length - len(old))


class UpdateInfo:
	"""One entry from the manifest."""

	def __init__(self, version, url, sha256, sizeBytes=None, changelogEn="", changelogHi=""):
		self.version = str(version or "")
		self.url = str(url or "")
		self.sha256 = str(sha256 or "").lower()
		self.sizeBytes = sizeBytes
		self.changelogEn = str(changelogEn or "")
		self.changelogHi = str(changelogHi or "")

	def usable(self):
		"""Whether this entry is complete enough to download and check."""
		return bool(self.version and self.url and len(self.sha256) == 64)


def parseManifest(text):
	"""Read one manifest. None when it does not hold a usable entry."""
	try:
		data = json.loads(text)
	except Exception:
		log.debugWarning("Volume Adjust: the update manifest is not valid JSON", exc_info=True)
		return None
	if not isinstance(data, dict):
		return None
	version = data.get("versionName") or data.get("version")
	size = data.get("sizeBytes")
	try:
		size = int(size) if size is not None else None
	except Exception:
		size = None
	info = UpdateInfo(
		version=version,
		url=data.get("addonUrl") or data.get("url") or "",
		sha256=data.get("sha256") or "",
		sizeBytes=size,
		changelogEn=data.get("changelogEn") or "",
		changelogHi=data.get("changelogHi") or "",
	)
	return info if info.usable() else None


def fetchText(url, timeout=TIMEOUT):
	"""The body at one address as text, or None."""
	request = urllib.request.Request(url, headers={"User-Agent": "VolumeAdjust-NVDA"})
	with urllib.request.urlopen(request, timeout=timeout) as response:
		return response.read().decode("utf-8", "replace")


def checkWithResult(currentVersion, opener=fetchText, urls=MANIFEST_URLS):
	"""Whether there is a newer version, and whether the check could be made at all.

	Three answers, because "nothing new" and "I could not find out" must never be
	told to the user as the same thing: "update" with the entry, "none" when the
	newest published version is the one installed, "error" when no manifest could
	be read or what was published cannot be used.
	"""
	for url in urls:
		try:
			text = opener(url)
		except Exception:
			log.debugWarning("Volume Adjust: could not read the update manifest at %s" % url, exc_info=True)
			continue
		info = parseManifest(text)
		if info is None:
			log.error("Volume Adjust: the update manifest at %s cannot be used" % url)
			return ("error", None)
		if isNewer(currentVersion, info.version):
			return ("update", info)
		return ("none", None)
	return ("error", None)


def check(currentVersion, opener=fetchText, urls=MANIFEST_URLS):
	"""The newest version on offer, or None when there is none or nothing could be read."""
	status, info = checkWithResult(currentVersion, opener=opener, urls=urls)
	return info if status == "update" else None


def download(info, opener=None, folder=None):
	"""Save the add-on file and check it. Returns the path, or None.

	The SHA-256 is what stands in for the signature the Android apps carry: an
	add-on file is not signed, so the manifest's hash is the only proof that what
	arrived is what was published.
	"""
	if info is None or not info.usable():
		return None
	opener = opener or _fetchBytes
	try:
		payload = opener(info.url)
	except Exception:
		log.error("Volume Adjust: could not download the update", exc_info=True)
		return None
	if not payload:
		return None
	if info.sizeBytes and len(payload) != info.sizeBytes:
		log.error(
			"Volume Adjust: the update is %d bytes, not the %d the manifest says" % (len(payload), info.sizeBytes),
		)
		return None
	digest = hashlib.sha256(payload).hexdigest()
	if digest != info.sha256:
		log.error("Volume Adjust: the update does not match the published SHA-256")
		return None
	try:
		folder = folder or tempfile.mkdtemp(prefix="volumeAdjustUpdate-")
		path = os.path.join(folder, "VolumeAdjust-%s.nvda-addon" % info.version)
		with open(path, "wb") as handle:
			handle.write(payload)
		return path
	except Exception:
		log.error("Volume Adjust: could not save the update", exc_info=True)
		return None


def _fetchBytes(url, timeout=TIMEOUT * 6):
	request = urllib.request.Request(url, headers={"User-Agent": "VolumeAdjust-NVDA"})
	with urllib.request.urlopen(request, timeout=timeout) as response:
		return response.read()


def inBackground(work, done=None, scheduler=None):
	"""Run work() in a worker thread, then hand its result to done on NVDA's thread."""

	def runner():
		try:
			result = work()
		except Exception:
			log.error("Volume Adjust: an update task failed", exc_info=True)
			result = None
		if done is None:
			return
		try:
			if scheduler is not None:
				scheduler(0, done, result)
			else:
				done(result)
		except Exception:
			log.debugWarning("Volume Adjust: could not report an update result", exc_info=True)

	thread = threading.Thread(target=runner, name="VolumeAdjustUpdate", daemon=True)
	thread.start()
	return thread
