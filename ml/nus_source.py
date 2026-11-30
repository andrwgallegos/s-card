"""Read authored English personal SMS as a weak ordinary-text training signal.

Chen & Kan, 2013, doi:10.1007/s10579-012-9197-9, sections 3.1 and 4.4.
The authors describe the corpus as open/public domain and request attribution.
The release has no individual spam/ham annotations or per-message receipt data.
It cannot supply a representative modern false-alarm estimate.

Use smsCorpus_en_xml_2015.03.09_all.zip from kite1988/nus-sms-corpus at
bf0a365170d324e61e4025edf363d400f1edd1a6 as nus-sms-en-2015.xml.zip.
The caller handles grouping, overlap exclusion, sampling and training weight.
"""
import hashlib
import html
from pathlib import Path
import re
import sys
import unicodedata
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.explorer_text import prepare_display_text

NUS_ZIP = "nus-sms-en-2015.xml.zip"
NUS_SHA = "bf73d77fce35c703dab21826cd2c1698205358c2c25b2d43da1f08671b825bdc"


def mask_public_body(text):
    """Replace recognizable contacts and standalone long numbers; names may remain."""
    text = unicodedata.normalize("NFKC", html.unescape(text))
    cleaned, _ = prepare_display_text(text)
    return re.sub(r"\b\d{4,}\b", "[NUMBER]", cleaned).strip()


def iter_nus_sent(directory):
    """Yield only masked text from English sent messages exported/uploaded from devices."""
    path = Path(directory) / NUS_ZIP
    if hashlib.sha256(path.read_bytes()).hexdigest() != NUS_SHA:
        raise ValueError(f"Unexpected NUS archive checksum for {path}")
    with ZipFile(path) as archive, archive.open(archive.namelist()[0]) as xml:
        for _, message in ElementTree.iterparse(xml, events=("end",)):
            if message.tag != "message":
                continue
            profile = message.find("messageProfile")
            collection = message.find("collectionMethod")
            if (profile is not None and collection is not None and
                    profile.get("type") == "send" and profile.get("language") == "en" and
                    collection.get("method") in {"SMS Upload", "SMS Export"}):
                body = mask_public_body(message.findtext("text") or "")
                if body:
                    yield body
            message.clear()
