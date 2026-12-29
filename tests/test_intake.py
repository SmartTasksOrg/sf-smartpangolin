"""Uploads: quarantine, cleaning and signatures. Every secret here is made up at run time."""
import base64
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from sf_smartpangolin import cli, intake

HF = "hf_" + "Ab3" * 11 + "x"
GH = "ghp_" + "a1B2" * 9
NBP = "nbp_" + "Zx9" * 12
STF = "STF-" + "AB12-CD34-EF56"
PEM = "-----BEGIN RSA PRIVATE KEY-----\n" + ("MIIEowIBAAKCAQEA" * 4 + "\n") * 6 + "-----END RSA PRIVATE KEY-----"
MAIL = "jane" + "@" + "corp.io"
PLANTED = [HF, GH, NBP, STF, "MIIEowIBAAKCAQEA", "s3cretpass!", "hunter2hunter2", "4111 1111 1111 1111", "555-123-4567", MAIL]
CLEAN = {
    "a.py": "print('hi')\nts=1735440000\nfolder='x-20261221-0741'\n",
    "r.md": "docs git@github.com:x/y.git\nCHECK_TOKEN_SHA256=" + "ab" * 32 + "\n",
    "ca.pem": "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----\n",
    "schema.sql": "create table t(id int);\n",
}
needs_ssh = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs ssh-keygen")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "CONFIG", tmp_path / "cfg")
    monkeypatch.delenv("SMARTPANGOLIN_SIGNERS", raising=False)
    monkeypatch.chdir(tmp_path)


def make(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def run(capsys, *args):
    code = cli.main([str(a) for a in args])
    return code, capsys.readouterr().out


def take(capsys, tmp_path, path, *args):
    code, out = run(capsys, "intake", path, "--delete-original", "--work", tmp_path / "work", *args)
    assert not [s for s in PLANTED if s in out]
    assert not list((tmp_path / "work" / "quarantine").glob("*"))
    return code, json.loads(out)


def test_clean_zip_is_used_as_it_is(tmp_path, capsys):
    z = make(tmp_path / "c.zip", CLEAN)
    before = z.read_bytes()
    code, r = take(capsys, tmp_path, z)
    assert (code, r["result"], r["use"]) == (0, "clean", str(z.resolve()))
    assert z.read_bytes() == before


def test_dirty_zip_is_cleaned_and_original_deleted(tmp_path, capsys):
    log = (
        f"t {HF} and {HF}\nTOKEN={NBP}\nlicence {STF}\nmail {MAIL} card 4111 1111 1111 1111 tel 555-123-4567\n"
        f"postgres://app:s3cretpass!@db/x\npassword = \"hunter2hunter2\"\nkeep 1735440000\n{PEM}\n"
    )
    inner = make(tmp_path / "i.zip", {"d/k.txt": GH})
    files = dict(CLEAN, **{"log.txt": log, "win.log": ("k " + GH).encode("utf-16"), "inv.txt": HF[:9] + "\u200b" + HF[9:]})
    files.update({".env": "A=1", ".git/config": "x", "t.db": b"\0\1", "id_rsa": PEM, "n.zip": inner.read_bytes()})
    z = make(tmp_path / "d.zip", files)
    code, r = take(capsys, tmp_path, z)
    assert (code, r["result"], z.exists()) == (0, "cleaned", False)
    with zipfile.ZipFile(r["use"]) as f:
        names = set(f.namelist())
        assert not {".env", ".git/config", "t.db", "id_rsa"} & names
        body = b"".join(f.read(n) for n in names if n != "n.zip").replace(b"\0", b"").decode("latin-1")
        with f.open("n.zip") as g, zipfile.ZipFile(g) as h:
            body += h.read("d/k.txt").decode()
        assert not [s for s in PLANTED if s in body]
        text = f.read("log.txt").decode()
        assert text.count("[SEC-CONT-HF_1]") == 2 and "keep 1735440000" in text and "postgres://app:[" in text
        assert all(f.read(k).decode() == v for k, v in CLEAN.items())
    assert take(capsys, tmp_path, Path(r["use"]))[1]["result"] == "clean"


@pytest.mark.parametrize("files", [{"../x": "a"}, {"/etc/x": "a"}, {"C:/x": "a"}, {"z": b"\0" * (60 << 20)}, {".env": "A=1"}])
def test_unsafe_or_empty_zips_are_held(tmp_path, capsys, files):
    code, r = take(capsys, tmp_path, make(tmp_path / "b.zip", files))
    assert (code, r["use"]) == (4, None)


def test_link_in_zip_is_held(tmp_path, capsys):
    info = zipfile.ZipInfo("ln")
    info.external_attr = 0o120777 << 16
    with zipfile.ZipFile(tmp_path / "l.zip", "w") as z:
        z.writestr(info, "/etc/passwd")
    assert take(capsys, tmp_path, tmp_path / "l.zip")[0] == 4


def test_never_deletes_unasked(tmp_path, capsys):
    z = make(tmp_path / "k.zip", {"a.txt": HF})
    run(capsys, "intake", z, "--work", tmp_path / "w")
    assert z.exists()


def test_public_key_checks(tmp_path):
    assert "PRIVATE" in intake.add_signer("a", PEM)
    assert intake.add_signer("a b", "ssh-ed25519 AAAA")
    assert intake.add_signer("a", "ssh-rsa AAAA")
    assert intake.add_signer("a", "ssh-ed25519 " + base64.b64encode(b"short").decode())


@needs_ssh
def test_setup_share_and_skill_end_to_end(tmp_path, capsys):
    key = tmp_path / "id"
    assert run(capsys, "setup-signing", "--name", "ana-pc", "--key", key, "--no-passphrase")[0] == 0
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("print(1)\n")
    (root / ".env").write_text("K=" + HF)
    (root / "notes.txt").write_text("X_TOKEN=" + NBP)      # pack does not know this format; the second scan does
    code, out = run(capsys, "share", "--root", root, "--work", tmp_path / "w")
    assert code == 0, out
    assert NBP not in out
    z = next(tmp_path.rglob("*_share_public.zip"))
    with zipfile.ZipFile(z) as f:
        assert "a.py" in f.namelist() and not {"notes.txt", ".env"} & set(f.namelist())

    # as uploads: each file gets its own prefix; checked by the unpacked skill, without the package
    up = tmp_path / "up"
    up.mkdir()
    for n, ext in enumerate(["", ".sha256", ".attest.json", ".attest.json.sig"]):
        shutil.copy(str(z) + ext, up / f"{n}{n}{n}{n}abcd-{z.name}{ext}")
    u = up / f"0000abcd-{z.name}"

    def skill(name):
        d = tmp_path / name
        with zipfile.ZipFile(tmp_path / f"{name}.skill") as f:
            f.extractall(d)
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "SMARTPANGOLIN_SIGNERS")}
        r = subprocess.run([sys.executable, "-I", str(d / "smartpangolin-first" / "scripts" / "intake.py"), "intake", str(u),
                            "--work", str(tmp_path / "w2")], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        return json.loads(r.stdout)

    mine = skill("smartpangolin-first")
    assert mine["result"] == "attested" and "ana-pc" in mine["attestation"]
    run(capsys, "skill", "--public", "--out", tmp_path / "pub.skill")
    public = skill("pub")
    assert public["result"] == "clean" and "trusted key" in public["attestation"]
    with zipfile.ZipFile(tmp_path / "pub.skill") as f:
        assert [n for n in f.namelist() if n.lower().endswith("skill.md")] == ["smartpangolin-first/SKILL.md"]
        assert not [n for n in f.namelist() if "ssh-ed25519 AAAAC3" in f.read(n).decode("utf-8", "ignore")]

    # any change to the zip or the attestation ends the trust
    att = up / f"2222abcd-{z.name}.attest.json"
    good = att.read_bytes()
    att.write_bytes(good.replace(b"ana", b"bob") if b"ana" in good else good.replace(b'"pii": true', b'"pii":  true'))
    assert skill("smartpangolin-first")["result"] != "attested"
    att.write_bytes(good)
    u.write_bytes(u.read_bytes() + b"x")
    assert "different file" in take(capsys, tmp_path, u)[1]["attestation"]


@needs_ssh
def test_attest_refuses_a_zip_with_secrets(tmp_path, capsys):
    run(capsys, "setup-signing", "--name", "a", "--key", tmp_path / "id", "--no-passphrase")
    z = make(tmp_path / "s.zip", {"a.txt": HF})
    assert run(capsys, "attest", z, "--work", tmp_path / "w")[0] == 3
    assert not Path(str(z) + ".attest.json").exists()


def test_missing_folder_is_not_clean_and_demo_finds_something(tmp_path, capsys):
    from sf_smartpangolin import core
    with pytest.raises(FileNotFoundError):
        core.scan(str(tmp_path / "nope"))
    assert cli.main(["--demo"]) == 0
    assert "BLOCKED" in capsys.readouterr().out
