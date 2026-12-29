"""
sf_smartpangolin.intake: check uploads before anything reads them, and sign what was checked.

  intake FILE...       quarantine, scan, clean; prints which file to use
  check PATH...        scan only; exit 3 on findings
  share [--root DIR]   pack a project, scan the zip again and sign it
  attest ZIP           scan a finished zip and sign the result
  setup-signing        make your signing key and your own copy of the skill
  trust NAME KEY       trust another person's public key (a .pub file or its text)
  skill [--public]     write the skill file (with your trusted keys, or with none)

A checksum shows that a zip has not changed. Only a signature shows who scanned it. Signatures use
the SSH format (`ssh-keygen -Y sign`, ed25519, namespace "smartpangolin") and are checked with
openssl or ssh-keygen. No matched value is ever printed or stored.
Exit codes: 0 usable, 2 usage or setup problem, 3 findings, 4 held (do not open the file).
"""

from __future__ import annotations

import argparse
import base64
import bisect
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import engine
from . import pii as sp_pii
from .api import pack

PKG = Path(__file__).resolve().parent
COMMANDS = {"intake", "check", "share", "attest", "setup-signing", "trust", "skill"}
CONFIG = Path(os.environ.get("SMARTPANGOLIN_HOME") or Path.home() / ".config" / "smartpangolin")
UPLOADS = [Path("/mnt/user-data/uploads")]
SCHEMA = "smartpangolin.attestation/v1"
NS = "smartpangolin"
MAX_FILES, MAX_BYTES, MAX_RATIO, MAX_TEXT, MAX_DEPTH = 100_000, 8 << 30, 200, 256 << 20, 3
LABEL = re.compile(r"\[(?:SEC|LOC|PII)-[A-Z0-9-]+_\d+\]")
PLACEHOLDER = re.compile(
    r"(?i)^(?:[$<{%`(]|your|example|change.?me|x{4,}|\*{3,}|placeholder|dummy|none$|null$|true$|false$|redacted)"
)
# Formats SmartPangolin 3.1.0 does not cover yet. (id, regex, group holding the secret)
EXTRA = [
    (i, re.compile(p), g)
    for i, p, g in [
        ("SEC-CONT-PEMENC", r"-----BEGIN ENCRYPTED PRIVATE KEY-----", 0),
        ("SEC-CONT-SMARTTASKS", r"\bSTF-[A-Z0-9][A-Z0-9-]{10,}\b", 0),
        ("SEC-CONT-NETBIRD", r"\bnbp_[A-Za-z0-9]{30,}\b", 0),
        (
            "SEC-CONT-BEARER",
            r"(?i)\bauthorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic)\s+([A-Za-z0-9._~+/=-]{16,})",
            1,
        ),
        (
            "SEC-CONT-ENVLINE",
            r"(?m)\b(?![A-Z0-9_]*(?:SHA\d*|HASH|FILE|PATH|URL|NAME|TTL)=)[A-Z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY)[A-Z0-9_]*=([^\s\"'(),;]{8,})",
            1,
        ),
    ]
]
VALUE_ONLY = {  # keep the name, replace the value
    "SEC-CONT-ASSIGN": re.compile(r"[:=]\s*[\"']([^\"'\n]*)[\"']\Z"),
    "SEC-CONT-AWSSEC": re.compile(r"([A-Za-z0-9/+=]{40})\Z"),
    "SEC-CONT-CONNSTR": re.compile(r"://[^\s:@/\"']+:([^\s:@/\"']+)@\Z"),
}
PEM_BLOCK = re.compile(
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----.*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|(?=\n\s*\n)|\Z)", re.S
)
WHOLE_FILE = {"SEC-CONT-PUTTY", "SEC-CONT-DOCKERAUTH"}
OK_MAIL = re.compile(
    r"(?i)^git@|@(?:[\w.-]+\.)?example\.(?:com|org|net)$|@users\.noreply\.github\.com$|\.(?:png|jpe?g|svg|gif|webp|css|js)$"
)


class Held(Exception):
    pass


def sha(p):
    return engine.sha256_file(Path(p))


def luhn(v):
    d = [int(c) for c in v if c.isdigit()][::-1]
    return sum(d[0::2] + [sum(divmod(2 * x, 10)) for x in d[1::2]]) % 10 == 0 and len(set(d)) > 1


class Scanner:
    def __init__(self, pii=True, local=False):
        self.rules = engine.compile_rules()
        self.pii, self.local = pii, local
        self.labels, self.counts = {}, {}  # value -> label lives in memory only and is never written
        self.notes = []

    def label(self, rule, value):
        if value not in self.labels:
            n = self.counts[rule] = self.counts.get(rule, 0) + 1
            self.labels[value] = f"[{rule}_{n}]"
        return self.labels[value]

    def spans(self, t):
        """(start, end, rule) of everything to replace."""
        out = []
        if "PRIVATE KEY-----" in t:
            out += [
                (m.start(), m.end(), "SEC-CONT-PEM")
                for m in PEM_BLOCK.finditer(t)
                if re.search(r"[A-Za-z0-9+/=]{32}", m[0]) and not LABEL.search(m[0])
            ]
        for rid, rx, _ in self.rules["content"]:
            if rid == "SEC-CONT-PEM":
                continue
            for m in rx.finditer(t):
                a, b = m.span()
                if rid in VALUE_ONLY:
                    v = VALUE_ONLY[rid].search(m[0])
                    if v:
                        a, b = m.start() + v.start(1), m.start() + v.end(1)
                if not LABEL.search(t[a:b]) and b > a:
                    out.append((a, b, rid))
        for rid, rx, g in EXTRA:
            if rid == "SEC-CONT-PEMENC":
                continue  # covered by PEM_BLOCK
            for m in rx.finditer(t):
                if not LABEL.search(m[g]) and not PLACEHOLDER.search(m[g]):
                    out.append((*m.span(g), rid))
        if self.local:
            for rid, rx, _ in self.rules["local"]:
                out += [(*m.span(), rid) for m in rx.finditer(t) if not LABEL.search(m[0])]
        if self.pii:
            starts = None
            for rid, rx, _ in sp_pii.PII_RULES:
                for m in rx.finditer(t):
                    v = m[0]
                    if rid == "PII-EMAIL" and OK_MAIL.search(v):
                        continue
                    if rid == "PII-CC" and not luhn(v):
                        continue
                    # Ten bare digits are far more often a timestamp, a folder date or an ID than a phone number.
                    if rid == "PII-PHONE" and not (
                        v[0] == "+" or re.search(r"(?:^|\D)(?:\(\d{3}\)|\d{3})[ .\-]\d{3}[ .\-]\d{4}$", v)
                    ):
                        continue
                    if starts is None:
                        starts = [0] + [i.end() for i in re.finditer("\n", t)]
                    i = bisect.bisect_right(starts, m.start()) - 1
                    line = t[starts[i] : starts[i + 1] if i + 1 < len(starts) else len(t)]
                    if len(line) < 500 and sp_pii.AUTHOR_RE.search(line):
                        continue
                    out.append((*m.span(), rid))
        # merge overlaps; the earliest, then longest, wins and swallows the rest
        out.sort(key=lambda s: (s[0], -s[1]))
        merged = []
        for a, b, r in out:
            if merged and a < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]), merged[-1][2])
            else:
                merged.append((a, b, r))
        return merged

    def text(self, t):
        """Returns (clean text or None to withhold, {rule: count})."""
        plain = engine._strip_invisible(t)
        s = self.spans(t)
        if len(plain) != len(t):  # a secret split by invisible characters
            p = self.spans(plain)
            if len(p) > len(s):
                t, s = plain, p
        hits = {}
        for _, _, r in s:
            hits[r] = hits.get(r, 0) + 1
        if WHOLE_FILE & hits.keys():
            return None, hits
        out, pos = [], 0
        for a, b, r in s:
            out += [t[pos:a], self.label(r, t[a:b])]
            pos = b
        return "".join(out) + t[pos:], hits

    def file(self, p, rel, depth, fix=True):
        """Clean one file in place. Returns a finding or None."""

        def drop(rule, why):
            if fix:
                p.unlink()
            return {"path": rel, "action": "withheld", "rules": {rule: 1}, "why": why}

        size = p.stat().st_size
        ext = p.suffix.lower()
        hit = engine.match_path_rules(p.name)
        with open(p, "rb") as f:
            head = f.read(8192)
        if hit and hit[0] == "SEC-PATH-PEM" and head.startswith(b"-----BEGIN") and b"PRIVATE" not in p.read_bytes():
            hit = None  # public certificate
        if hit and hit[0] != "OPS-BACKUP" and not (ext == ".sql" and b"\0" not in head):
            return drop(hit[0], hit[1])
        if zipfile.is_zipfile(p):
            if depth >= MAX_DEPTH:
                return drop("OPS-NESTED", "zip nested too deeply to check")
            sub = Path(tempfile.mkdtemp(prefix=".nested-", dir=str(self.qdir)))
            try:
                try:
                    unzip(p, sub)
                except Held as e:
                    return drop("OPS-NESTED", f"inner zip not checkable: {e}")
                f = self.tree(sub, depth + 1, fix, rel + "!/")
                if not f:
                    return None
                if fix:
                    p.unlink()
                    rezip(sub, p)
                rules = {}
                for x in f:
                    for k, v in x["rules"].items():
                        rules[k] = rules.get(k, 0) + v
                return {"path": rel, "action": "cleaned", "rules": rules, "inside": f}
            finally:
                shutil.rmtree(sub, ignore_errors=True)
        if size > MAX_TEXT:
            return drop("OPS-OVERSIZE", f"larger than {MAX_TEXT >> 20} MB")
        raw = p.read_bytes()
        bom16 = raw[:2] in (b"\xff\xfe", b"\xfe\xff")  # PowerShell's > writes UTF-16
        if b"\0" in raw[:8192] and not bom16:
            if ext in engine.BINARY_SAFE_EXTS:
                h = engine._binary_secret_scan(raw, self.rules)
                strong = [x for x in h if x["rule"] not in ("SEC-CONT-TELEGRAM",)]
                if strong:
                    return drop(strong[0]["rule"], "secret inside an image or font")
                self.notes.append(rel)
                return None
            return drop("OPS-BINARY", "binary content cannot be checked")
        for enc in ("utf-16",) if bom16 else ("utf-8", "latin-1"):
            try:
                t = raw.decode(enc)
                break
            except UnicodeDecodeError:
                t = None
        if t is None:
            return drop("OPS-UNDECODABLE", "not readable as text")
        new, hits = self.text(t)
        if not hits:
            return None
        if new is None:
            return drop(next(iter(WHOLE_FILE & hits.keys())), "credential file")
        if fix:
            p.write_bytes(new.encode(enc))
        return {"path": rel, "action": "cleaned", "rules": hits}

    def tree_check(self, box, d):
        self.qdir = d
        return self.tree(box, fix=False)

    def tree(self, root, depth=0, fix=True, prefix=""):
        found = []
        for d, dirs, files in os.walk(root):
            for n in sorted(dirs):
                r = engine.match_dir_rules(n)
                if r and r[0].startswith("SEC-"):
                    dirs.remove(n)
                    q = Path(d, n)
                    found.append(
                        {
                            "path": prefix + q.relative_to(root).as_posix() + "/",
                            "action": "withheld",
                            "rules": {r[0]: 1},
                            "why": r[1],
                        }
                    )
                    if fix:
                        shutil.rmtree(q)
            dirs.sort()
            for n in sorted(files):
                q = Path(d, n)
                f = self.file(q, prefix + q.relative_to(root).as_posix(), depth, fix)
                if f:
                    found.append(f)
        return found


def unzip(src, dest):
    """Extract without trusting the zip: no links, no escapes, no bombs, no passwords."""
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError):
        raise Held("damaged zip")
    with z:
        info = z.infolist()
        total = sum(i.file_size for i in info)
        seen = set()
        if len(info) > MAX_FILES:
            raise Held("too many files")
        if total > MAX_BYTES or (total > 50 << 20 and total > MAX_RATIO * max(1, os.path.getsize(src))):
            raise Held("expands to an unreasonable size")
        if shutil.disk_usage(dest).free < total * 2 + (200 << 20):
            raise Held("not enough disk space")
        for i in info:
            name = i.filename.replace("\\", "/")
            parts = [x for x in name.split("/") if x not in ("", ".")]
            if i.flag_bits & 1:
                raise Held("password-protected zip")
            if name.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", name) or "\0" in name:
                raise Held("a file name points outside the zip")
            if stat.S_ISLNK(i.external_attr >> 16):
                raise Held("contains a link")
            if not parts:
                continue
            t = Path(dest, *parts)
            if name.endswith("/"):
                t.mkdir(parents=True, exist_ok=True)
                continue
            if t in seen:
                raise Held("two files have the same name")
            seen.add(t)
            try:
                t.parent.mkdir(parents=True, exist_ok=True)
                left = i.file_size
                with z.open(i) as a, open(t, "xb") as b:
                    while chunk := a.read(1 << 20):
                        left -= len(chunk)
                        if left < 0:
                            raise Held("a file is larger than it claims")
                        b.write(chunk)
            except (zipfile.BadZipFile, NotImplementedError, OSError, RuntimeError, EOFError) as e:
                raise Held(f"cannot extract ({type(e).__name__})")
            if (i.external_attr >> 16) & 0o111:
                t.chmod(0o755)


def rezip(root, out):
    part = Path(str(out) + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            i = zipfile.ZipInfo(p.relative_to(root).as_posix(), engine.FIXED_ZIP_DATE)
            i.compress_type = zipfile.ZIP_DEFLATED
            i.external_attr = (stat.S_IFREG | (0o755 if p.stat().st_mode & 0o100 else 0o644)) << 16
            with open(p, "rb") as a, z.open(i, "w", force_zip64=p.stat().st_size > 1 << 31) as b:
                shutil.copyfileobj(a, b, 1 << 20)
    os.replace(part, out)


# ------------------------------------------------------------ attestation
def side_file(z, suffix):
    """name.zip.sha256 next to it. Uploads get an 8-character prefix that differs per file, so compare without it."""

    def strip(n):
        return re.sub(r"^[0-9a-f]{8}-", "", n)

    want = strip(z.name) + suffix
    return next((p for p in sorted(z.parent.iterdir()) if p.is_file() and strip(p.name) == want), None)


def signer(message, sig):
    """Name of the trusted key that signed message, or None. Reads the format of `ssh-keygen -Y sign`
    (ed25519 only) and checks it with openssl, so ssh-keygen is not needed here."""

    def take(b):
        n = int.from_bytes(b[:4], "big")
        if len(b) < 4 + n:
            raise ValueError
        return b[4 : 4 + n], b[4 + n :]

    def pack_(x):
        return len(x).to_bytes(4, "big") + x

    try:
        b = base64.b64decode("".join(x for x in sig.split("\n") if "-----" not in x), validate=False)
        if b[:10] != b"SSHSIG\0\0\0\1":
            return None
        pub, b = take(b[10:])
        ns, b = take(b)
        res, b = take(b)
        alg, b = take(b)
        sg, b = take(b)
        kind, sg = take(sg)
        raw, rest = take(sg)
        pk, k = take(pub)
        k, more = take(k)
        if (
            ns != NS.encode()
            or kind != b"ssh-ed25519"
            or pk != b"ssh-ed25519"
            or len(raw) != 64
            or len(k) != 32
            or rest
            or more
            or b
        ):
            return None
        digest = {b"sha512": hashlib.sha512, b"sha256": hashlib.sha256}[alg](message).digest()
        who = None
        for line in signers_file().read_text(encoding="utf-8").splitlines():
            f = line.split("#")[0].split()
            if len(f) >= 3 and "ssh-ed25519" in f and base64.b64decode(f[f.index("ssh-ed25519") + 1]) == pub:
                who = f[0]
        if not who:
            return None
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            if shutil.which("openssl"):
                (t / "k").write_bytes(bytes.fromhex("302a300506032b6570032100") + k)
                (t / "s").write_bytes(raw)
                (t / "m").write_bytes(b"SSHSIG" + pack_(ns) + pack_(res) + pack_(alg) + pack_(digest))
                cmd = [
                    "openssl",
                    "pkeyutl",
                    "-verify",
                    "-pubin",
                    "-keyform",
                    "DER",
                    "-inkey",
                    str(t / "k"),
                    "-rawin",
                    "-in",
                    str(t / "m"),
                    "-sigfile",
                    str(t / "s"),
                ]
                if subprocess.run(cmd, capture_output=True).returncode == 0:
                    return who
            if shutil.which("ssh-keygen"):  # also covers an openssl too old for ed25519
                (t / "sig").write_text(sig)
                (t / "who").write_text(f"{who} ssh-ed25519 {base64.b64encode(pub).decode()}\n")
                cmd = ["ssh-keygen", "-Y", "verify", "-f", str(t / "who"), "-I", who, "-n", NS, "-s", str(t / "sig")]
                if subprocess.run(cmd, input=message, capture_output=True).returncode == 0:
                    return who
        return None
    except (ValueError, KeyError, IndexError, OSError):
        return None


def signers_file():
    """Trusted public keys: the skill's own list, or yours."""
    return Path(os.environ.get("SMARTPANGOLIN_SIGNERS") or CONFIG / "allowed_signers")


def structure_ok(z):
    """SmartPangolin's own verify, silenced, plus what its manifest says."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), zipfile.ZipFile(z) as f:
            if f.testzip() or sum(i.file_size for i in f.infolist()) > MAX_BYTES:
                return None
            man = json.loads(f.read("_SHARE/MANIFEST.json"))
            pol = json.loads(f.read("_SHARE/POLICY.json"))
            if engine.verify_zip(Path(z)) != 0:
                return None
        return {
            "policy": man["policy_version"],
            "tool": man["tool_version"],
            "pii": bool(pol.get("user_overrides", {}).get("pii")),
            "overrides": len(man.get("overrides", [])),
        }
    except Exception:
        return None


def attested(z, digest, opt):
    """(trusted, sentence)"""
    a, s = side_file(z, ".attest.json"), side_file(z, ".attest.json.sig")
    if a and s:
        try:
            rec = json.loads(a.read_text())
        except ValueError:
            return False, "the attestation is unreadable"
        if rec.get("schema") != SCHEMA or rec.get("zip_sha256") != digest:
            return False, "the attestation belongs to a different file"
        who = signer(a.read_bytes(), s.read_text())
        if not who:
            return False, "not signed by a trusted key"
        if rec.get("rules_sha256") != ruleset():
            return False, f"signed by {who}, but with other scan rules than the current ones"
        if (opt.pii and not rec.get("pii")) or (opt.local and not rec.get("local")):
            return False, f"signed by {who}, but for a lighter scan"
        return True, f"signed by {who}, unchanged, same rules"
    h = side_file(z, ".sha256")
    if not h:
        return False, "no attestation"
    if (h.read_text().split() or [""])[0].lower() != digest:
        return False, "the .sha256 file does not match this zip"
    st = structure_ok(z)
    if not st:
        return False, "the checksum matches, but the SmartPangolin records inside are missing or do not add up"
    if st["policy"] != engine.POLICY_VERSION:
        return (
            False,
            f"checksum and records match, but it was scanned with older rules ({st['policy']}, now {engine.POLICY_VERSION})",
        )
    if st["overrides"] or (opt.pii and not st["pii"]):
        return False, "checksum and records match, but the scan skipped personal data or allowed exceptions"
    if opt.trust_unsigned:
        return True, "checksum and records match (unsigned, accepted by --trust-unsigned)"
    return False, "checksum and records match, but nothing is signed, so they do not prove a scan ran"


def ruleset():
    h = hashlib.sha256(engine.policy_fingerprint().encode())
    h.update((PKG / "intake.py").read_bytes().replace(b"\r\n", b"\n"))
    h.update((PKG / "pii.py").read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


# ------------------------------------------------------------ commands
def summary(found):
    rules = {}
    for f in found:
        for k, v in f["rules"].items():
            rules[k] = rules.get(k, 0) + v
    return dict(sorted(rules.items()))


@contextlib.contextmanager
def quarantine(work):
    q = work / "quarantine"
    q.mkdir(parents=True, exist_ok=True)
    os.chmod(q, 0o700)
    for old in q.iterdir():  # left by a run that was killed
        if os.name == "nt":  # os.kill(pid, 0) is not a harmless test on Windows
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
            continue
        try:
            os.kill(int(old.name.split("-")[0]), 0)
        except (ValueError, ProcessLookupError):
            shutil.rmtree(old, ignore_errors=True)
        except (PermissionError, OSError):
            pass
    d = Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=q))
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def look(src, sc, d, fix=True):
    """Put a copy of src in quarantine d and scan it. Returns findings."""
    sc.qdir = d
    box = d / "files"
    box.mkdir()
    if src.is_dir():
        shutil.copytree(src, box / src.name, symlinks=False)
    elif zipfile.is_zipfile(src):
        unzip(src, box)
    else:
        shutil.copyfile(src, box / re.sub(r"^[0-9a-f]{8}-", "", src.name))
    return sc.tree(box, fix=fix)


def intake(src, opt):
    t0 = time.time()
    src = src.resolve()
    r = {"file": src.name, "result": "held", "use": None}
    if not src.is_file():
        r["why"] = "file not found"
        return r
    try:
        digest = sha(src)
        isz = zipfile.is_zipfile(src)
        trusted = False
        if isz:
            trusted, r["attestation"] = attested(src, digest, opt)
        if trusted:
            r.update(result="attested", use=str(src))
            return r
        with quarantine(opt.work) as d:
            sc = Scanner(opt.pii, opt.local)
            found = look(src, sc, d)
            if sc.notes:
                r["images_not_read"] = len(sc.notes)
            if not found:
                r.update(result="clean", use=str(src))
                return r
            box = d / "files"
            if again := Scanner(opt.pii, opt.local).tree_check(box, d):
                raise Held("still not clean after cleaning: " + ", ".join(summary(again)))
            out = opt.work / "clean"
            out.mkdir(exist_ok=True)
            base = re.sub(r"^[0-9a-f]{8}-", "", src.name)
            stem, ext = os.path.splitext(base)
            out = out / f"{stem}.clean-{digest[:8]}{ext}"
            r["deleted_original"] = False
            if opt.delete_original or any(
                u in src.parents for u in UPLOADS
            ):  # never delete a file on someone's own computer unasked
                with contextlib.suppress(OSError):
                    src.unlink()
                    r["deleted_original"] = True
            left = [p for p in box.rglob("*") if p.is_file()]
            r.update(changes=summary(found), files=found)
            if not left:
                r["why"] = "nothing in it could be passed on"
                return r
            if isz:
                (box / "_PANGOLIN").mkdir(exist_ok=True)
                (box / "_PANGOLIN/CLEANING.json").write_text(
                    json.dumps(
                        {
                            "original_sha256": digest,
                            "policy": engine.POLICY_VERSION,
                            "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            "files": found,
                        },
                        indent=1,
                    )
                )
                rezip(box, out)
            else:
                shutil.move(str(left[0]), out)
            r.update(result="cleaned", use=str(out))
        return r
    except Held as e:
        r.update(result="held", use=None, why=str(e))
        return r
    except Exception as e:
        r.update(result="held", use=None, why=f"scan failed ({type(e).__name__})")
        return r  # no message: it could quote the content
    finally:
        r["seconds"] = round(time.time() - t0, 2)


# ------------------------------------------------------------ signing and setup
def scan_only(p, opt):
    """(findings, None) or (None, reason it could not be checked)."""
    try:
        with quarantine(opt.work) as d:
            return look(p.resolve(), Scanner(opt.pii, opt.local), d, fix=False), None
    except Held as e:
        return None, str(e)
    except Exception as e:
        return None, f"scan failed ({type(e).__name__})"


def show(found):
    for f in found:
        print(f"  {f['path']}: " + ", ".join(f"{k} x{v}" for k, v in f["rules"].items()))


def sign_zip(z, opt):
    """Scan z and, only when nothing is found, write z.attest.json and its signature."""
    if not zipfile.is_zipfile(z):
        print(f"{z} is not a zip")
        return 2
    key = Path(opt.key) if opt.key else signing_key()
    if not key or not key.is_file():
        print("No signing key. Run setup-signing first, or give --key FILE.")
        return 2
    before = sha(z)
    found, why = scan_only(z, opt)
    if found is None:
        print(f"HELD {z.name}: {why}. Not signed.")
        return 4
    if found:
        show(found)
        print(f"FOUND {z.name}: {len(found)} file(s) need cleaning. Not signed.")
        return 3
    if sha(z) != before:
        print("The zip changed during the scan. Not signed.")
        return 4
    a = Path(str(z) + ".attest.json")
    s = Path(str(a) + ".sig")
    if s.exists():
        s.unlink()
    rec = {
        "schema": SCHEMA,
        "zip": z.name,
        "zip_sha256": before,
        "policy": engine.POLICY_VERSION,
        "rules_sha256": ruleset(),
        "tool": engine.VERSION,
        "pii": opt.pii,
        "local": opt.local,
        "scanned_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    a.write_bytes((json.dumps(rec, sort_keys=True) + "\n").encode())
    if (
        subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", NS, str(a)]).returncode
        or not s.exists()
    ):
        a.unlink()
        print("Not signed: ssh-keygen reported a problem.")
        return 4
    print("SIGNED. Send these three files together:")
    for p in (z, a, s):
        print(f"  {p}")
    return 0


def signing_key():
    try:
        return Path(json.loads((CONFIG / "signing.json").read_text(encoding="utf-8"))["key"])
    except (OSError, ValueError, KeyError):
        return None


def add_signer(name, text):
    """Trust one ed25519 public key under a name. Returns an error or None."""
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$", name):
        return "the name may hold letters, digits, dot, dash, underscore and @"
    if "PRIVATE KEY" in text:
        return "that is a PRIVATE key. Never share it; use the file that ends in .pub"
    m = re.match(r"^ssh-ed25519\s+([A-Za-z0-9+/=]+)(?:\s|$)", text.strip())
    if not m or "\n" in text.strip():
        return "not an ed25519 public key (one line that starts with ssh-ed25519)"
    try:
        if len(base64.b64decode(m[1], validate=True)) != 51:
            raise ValueError
    except ValueError:
        return "the public key is damaged"
    f = CONFIG / "allowed_signers"
    CONFIG.mkdir(parents=True, exist_ok=True)
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    lines = [x for x in lines if x.strip() and x.split()[0] != name and m[1] not in x.split()]
    lines.append(f'{name} namespaces="{NS}" ssh-ed25519 {m[1]}')
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return None


def build_skill(out, public=False):
    """Write the skill from this very code, so skill and package always hold the same rules."""
    top = "smartpangolin-first/"
    f = CONFIG / "allowed_signers"
    keys = "" if public or not f.exists() else f.read_text(encoding="utf-8")
    head = '# One line per trusted person or computer: NAME namespaces="smartpangolin" ssh-ed25519 AAAA...\n'
    items = {"keys/allowed_signers": (head + keys).encode()}
    for p in sorted(PKG.rglob("*")):
        rel = p.relative_to(PKG).as_posix()
        if p.is_file() and p.suffix != ".pyc" and not rel.startswith(("skill/", "demo_repo/")):
            items["vendor/sf_smartpangolin/" + rel] = p.read_bytes()
    for p in sorted((PKG / "skill").rglob("*")):
        if p.is_file() and p.suffix != ".pyc":
            rel = p.relative_to(PKG / "skill").as_posix()
# A skill may hold one SKILL.md only, so the packed copy keeps its other name.
            place = {"launcher.txt": "scripts/intake.py", "skill-text.txt": "SKILL.md"}.get(rel, rel)
            items[place] = p.read_bytes()
            items["vendor/sf_smartpangolin/skill/" + rel] = p.read_bytes()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(items):
            i = zipfile.ZipInfo(top + name, engine.FIXED_ZIP_DATE)
            i.compress_type = zipfile.ZIP_DEFLATED
            i.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(i, items[name].replace(b"\r\n", b"\n"))
    return out


def cmd_setup(opt):
    if not shutil.which("ssh-keygen"):
        print(
            "ssh-keygen is missing. Windows: Settings > System > Optional features > OpenSSH Client. Linux: install openssh-client."
        )
        return 2
    host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().lower()).strip("-") or "my-computer"
    name = opt.name
    if not name:
        name = (input(f"Name to sign as [{host}]: ").strip() if sys.stdin.isatty() else "") or host
    key = Path(opt.key).expanduser() if opt.key else Path.home() / ".ssh" / "smartpangolin_signing"
    pub = Path(str(key) + ".pub")
    if key.exists():
        print(f"Using your existing key {key}")
        if not pub.exists():
            print(f'{pub} is missing. Recreate it with: ssh-keygen -y -f "{key}"')
            return 2
    else:
        key.parent.mkdir(parents=True, exist_ok=True)
        print("Making a signing key. A passphrase protects it if this computer is copied or stolen.")
        cmd = ["ssh-keygen", "-q", "-t", "ed25519", "-C", "smartpangolin " + name, "-f", str(key)]
        if opt.no_passphrase:
            cmd += ["-N", ""]
        if subprocess.run(cmd).returncode:
            print("No key was made.")
            return 2
    err = add_signer(name, pub.read_text(encoding="utf-8"))
    if err:
        print(f"Cannot use this key: {err}")
        return 2
    (CONFIG / "signing.json").write_text(
        json.dumps({"name": name, "key": str(key.resolve())}, indent=1) + "\n", encoding="utf-8"
    )
    out = build_skill(Path(opt.out or "smartpangolin-first.skill"))
    print(f"\nPrivate key, never share it:  {key}")
    print(f"Public key, safe to share:    {pub}")
    print(f"Your own skill, trusts you:   {Path(out).resolve()}")
    print("\nNext: add that .skill file to your Claude account. Then sign a project with the share command.")
    return 0


def cmd_share(opt):
    root = Path(opt.root).resolve()
    left_out = []
    for _ in range(4):
        res = pack(root, share=opt.share, pii=opt.pii, rebuild_tree=True, exclude_paths=left_out)
        found, why = scan_only(res.zip_path, opt)
        if found is None:
            print(f"HELD {res.zip_path.name}: {why}. Not signed.")
            return 4
        raw = {f["path"] for f in res.manifest["files"]}
        more = sorted({f["path"] for f in found} & raw)
        if not found:
            print(
                f"Packed {res.included_count} files, left out {res.excluded_count}"
                + (f", {len(left_out)} of them after the second scan" if left_out else "")
                + "."
            )
            return sign_zip(res.zip_path, opt)
        if not more:
            break
        show([f for f in found if f["path"] in raw])
        print("Leaving these out and packing again.")
        for q in (res.zip_path, Path(str(res.zip_path) + ".sha256"), res.zip_path.with_suffix(".report.md")):
            if q.exists():
                q.unlink()
        left_out += more
    show(found)
    print("Still finding something. Not signed.")
    return 3


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="sf-smartpangolin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, text, scan=True):
        p = sub.add_parser(name, help=text, description=text)
        if scan:
            p.add_argument("--no-pii", dest="pii", action="store_false", help="Do not look for personal data")
            p.add_argument(
                "--local", action="store_true", help="Also private IPs, internal host names and user folders"
            )
            p.add_argument(
                "--work",
                type=Path,
                default=Path(tempfile.gettempdir()) / "smartpangolin",
                help="Folder for quarantine and clean copies",
            )
        return p

    p = add("intake", "Quarantine, scan and clean files; print which one to use")
    p.add_argument("paths", nargs="+", type=Path)
    p.add_argument("--trust-unsigned", action="store_true", help="Accept a zip on its checksum and records alone")
    p.add_argument("--delete-original", action="store_true", help="Delete an original that had to be cleaned")
    p = add("check", "Scan only; exit 3 on findings")
    p.add_argument("paths", nargs="+", type=Path)
    p = add("attest", "Scan a finished zip and sign the result")
    p.add_argument("paths", nargs="+", type=Path)
    p.add_argument("--key", help="Signing key (default: the one from setup-signing)")
    p = add("share", "Pack a project, scan the zip again and sign it")
    p.add_argument("--root", default=os.getcwd())
    p.add_argument("--share", choices=["public", "private"], default="public")
    p.add_argument("--key", help="Signing key (default: the one from setup-signing)")
    p = add("setup-signing", "Make your signing key and your own copy of the skill", False)
    p.add_argument("--name")
    p.add_argument("--key", help="Where the key is or goes (default: ~/.ssh/smartpangolin_signing)")
    p.add_argument("--out", help="Skill file to write (default: smartpangolin-first.skill here)")
    p.add_argument(
        "--no-passphrase",
        action="store_true",
        help="For automation; anyone who copies the key file can then sign as you",
    )
    p = add("trust", "Trust another person's public key", False)
    p.add_argument("name")
    p.add_argument("pubkey", help="Path of their .pub file, or its text in quotes")
    p = add("skill", "Write the skill file", False)
    p.add_argument("--public", action="store_true", help="With no trusted keys, for publishing")
    p.add_argument("--out", default="smartpangolin-first.skill")
    o = ap.parse_args(argv)
    if o.cmd == "setup-signing":
        return cmd_setup(o)
    if o.cmd == "skill":
        print(f"wrote {build_skill(Path(o.out), o.public)}")
        return 0
    if o.cmd == "trust":
        q = Path(o.pubkey)
        err = add_signer(
            o.name, q.read_text(encoding="utf-8") if not o.pubkey.startswith("ssh-") and q.is_file() else o.pubkey
        )
        print(
            f"Not added: {err}"
            if err
            else f"{o.name} is trusted here. Run the skill command and add the new file to Claude to trust them there too."
        )
        return 2 if err else 0
    o.work = o.work.resolve()
    o.work.mkdir(parents=True, exist_ok=True)
    if o.cmd == "share":
        return cmd_share(o)
    code = 0
    for p in o.paths:
        if o.cmd == "intake":
            r = intake(p, o)
            print(json.dumps(r, indent=1))
            code = max(code, 4 if r["result"] == "held" else 0)
        elif o.cmd == "attest":
            code = max(code, sign_zip(p, o))
        else:
            found, why = scan_only(p, o)
            if found is None:
                print(f"HELD {p.name}: {why}")
                code = 4
            elif found:
                show(found)
                print(f"FOUND {p.name}: {len(found)} file(s) need cleaning")
                code = max(code, 3)
            else:
                print(f"CLEAN {p.name}")
    return code


if __name__ == "__main__":
    sys.exit(main())
