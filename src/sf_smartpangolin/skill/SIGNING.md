# Sign your zips with SmartPangolin

You sign a zip on your computer after SmartPangolin has scanned it. Claude then checks the signature and uses the zip
straight away. A zip without a signature you trust is scanned, and cleaned if needed, before Claude opens it.

- Project: https://github.com/SmartTasksOrg/sf-smartpangolin
- Package: https://pypi.org/project/sf-smartpangolin/

The package name is `sf-smartpangolin`. Packages called `smartpangolin` or `pango` are not this project.

## What you need

- Python 3.8 or later.
- OpenSSH. Windows 10 and 11, macOS and most Linux systems have it; check with `ssh -V`. If it is missing on Windows:
  Settings > System > Optional features > OpenSSH Client.

## 1. Install

```
python -m pip install "sf-smartpangolin>=3.2.0"
```

Use `python3` instead of `python` on macOS and Linux. If pip finds no version 3.2.0, or refuses to install into a managed
system Python, use the skill file, which holds the same code and needs no installation: download
`smartpangolin-first.skill` from https://github.com/SmartTasksOrg/sf-smartpangolin/releases, then

```
python -m zipfile -e smartpangolin-first.skill .
cd smartpangolin-first
```

and type `python scripts/intake.py` wherever this page says `sf-smartpangolin`.

## 2. Make your key, once per computer

```
sf-smartpangolin setup-signing
```

It asks for a name and a passphrase, and makes:

| File | What it is |
|---|---|
| `.ssh/smartpangolin_signing` in your home folder | your **private** key. Never share, upload or paste it |
| `.ssh/smartpangolin_signing.pub` | your **public** key. Safe to share |
| `smartpangolin-first.skill` in the current folder | your own copy of the skill, which trusts your public key |

## 3. Add the skill to Claude

Add **your own** `smartpangolin-first.skill` in Claude's settings for skills (some organisations switch this off). For Claude
Code, unpack it into the skills folder instead: `python -m zipfile -e smartpangolin-first.skill ~/.claude/skills`.

The public skill from the releases page trusts nobody, so it scans everything. Only a copy made by step 2 accepts your signature.

## 4. Share a project

```
sf-smartpangolin share --root path/to/project
```

It packs the project without secrets and personal data, scans the finished zip again, and signs it. Attach all three files:
the `.zip`, the `.zip.attest.json` and the `.zip.attest.json.sig`. To sign a zip you already have: `sf-smartpangolin attest FILE.zip`.

## Teams

Send colleagues your `.pub` file. Each person who wants to accept your zips runs

```
sf-smartpangolin trust your-name path/to/your.pub
sf-smartpangolin skill
```

and adds the new skill file to Claude. Get the `.pub` file from the person directly: whoever you add here can skip the scan.
To stop trusting someone, delete their line in `.config/smartpangolin/allowed_signers` in your home folder and run `skill` again.

## If something goes wrong

- **Scanned although it was signed.** Attach all three files and do not rename or re-zip. The computer and the skill must also
  hold the same version: after an update, run `sf-smartpangolin skill` and add the new file.
- **FOUND, not signed.** The zip holds something that looks like a secret or personal data. Remove it, or sign another zip.
- **Lost or stolen key.** Everyone who trusts it must remove its line. Then move the old key away and run `setup-signing` again.

## What a signature does not promise

It shows that the holder of the key ran this scan and that the zip has not changed since. The scan knows common formats only,
so an unusual secret can still get through. Text pasted into a chat is read before any skill can run. The skill is a rule Claude
follows, not a lock.
