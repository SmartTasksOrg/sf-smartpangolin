# SmartPangolin for Claude

Ask Claude to check a file with SmartPangolin before it reads or shares it. The file is scanned in a separate folder.
Secrets and personal data are replaced with labels such as `[SEC-CONT-HF_1]`, and Claude works from the clean copy. A zip
that was scanned and signed on a computer you trust is accepted without a new scan.

## Install

In Claude Code:

```
/plugin install smartpangolin --marketplace SmartTasksOrg/sf-smartpangolin
```

## Try it

- "Check this zip with SmartPangolin before you open it, then summarise the logs."
- "Is it safe to share this folder? Run a leak check first."
- "Help me set up signing, so my zips are accepted without a new scan."

## What it runs

The skill has Claude run one Python script, included here as readable source. It needs Python 3.8 or later. It starts `openssl` or
`ssh-keygen` to check or make signatures, and `git` to list files when you pack a project. It makes no network connections and
installs nothing.

| It touches | How |
|---|---|
| Files you ask it to check | copied to a private temporary folder that is deleted after the scan |
| An upload that had to be cleaned, in Claude's cloud workspace | the copy in the workspace is **deleted**, so only the clean copy is used |
| Files on your own computer | never deleted, unless `--delete-original` is given |
| `.ssh/smartpangolin_signing` and `.config/smartpangolin` in your home folder | written only when you set up signing |

## Privacy

The script collects nothing and sends nothing to SmartTasks or anyone else. Reports name the file and the kind of finding,
never the value. The files you give Claude are handled by Claude as usual, and the original upload stays with your chat.

## Limits

It finds known formats only, so an unusual secret can get through. Text pasted into a message is read before any skill can run.
Programs, PDFs and databases cannot be checked and are left out of a cleaned zip. It is a check that Claude runs, not a lock.

## If something goes wrong

- **`held`**: the file is damaged, protected by a password or unsafe to unpack. Make a new zip.
- **A signed zip is scanned anyway**: attach the `.zip`, `.attest.json` and `.attest.json.sig` files together, and use the same
  version on both sides. See [SIGNING.md](skills/smartpangolin/SIGNING.md).

Help: https://github.com/SmartTasksOrg/sf-smartpangolin/issues. Security reports:
https://github.com/SmartTasksOrg/sf-smartpangolin/security/policy. License: Apache-2.0.
