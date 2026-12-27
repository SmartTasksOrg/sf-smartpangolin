# sf-smartpangolin — scrub secrets before you ship — deterministic, fail-closed packager

**Scan and package a folder so no API key, token or credential leaves in what you distribute.**

```
pip install sf-smartpangolin        # one command · imports out of the box
```

Keywords: secret scanning · prevent secret leaks · API key detection · safe packaging · credential scrubbing · pre-publish scan · supply-chain hygiene · .env leak prevention.

🏛 **Maps to:** NIST SI-7 / SA · ISO 27001 A.8.24–8.28 · EU AI Act Art.12 — supporting technical controls + audit evidence, **not** a compliance product (see COMPLIANCE-CROSSWALK.md; not legal advice).

---

## 🔎 Symptoms you may be seeing

- A **secret (API key, token, .env) leaked** into something you published.
- You're **not sure what's inside a zip/package** before you distribute it.
- Scrubbing is **manual and inconsistent** — easy to miss a file.
- You want a **fail-closed packager** that refuses to ship when it finds a secret.

## 👥 Who this is for

Anyone who publishes code, data or model artifacts and cannot afford a credential leak.

## ⚠️  The problem

A single committed key is a breach. Packaging has to scan deterministically and fail closed — refuse to produce the artifact — rather than hope a human noticed the .env.

## 🔥  The risk

| if this happens … | area | unchecked |
|---|---|:--:|
| key/token in the bundle | secret leak | ✕ shipped |
| unknown zip contents | supply-chain hygiene | ✕ blind |
| manual scrub | consistency | ✕ missed |

## ✅  The solution

```python
from sf_smartpangolin import scan
result = scan("/path/to/your/project")      # ScanResult(findings, verdict, policy_hash)
# findings flags each secret; verdict is fail-closed when any are found
```

## 🔌  Snaps into your stack

| you have | the one line |
|---|---|
| a folder to ship | `scan(root)` → ScanResult |
| a package to produce | `pack(...)` (fail-closed on findings) |
| a received zip | `verify_zip(...)` |
| a policy fingerprint | `policy_fingerprint` for audit |

## ▶  Reproduce *your* symptom in 60 seconds

```
python -m pytest tests/test_symptoms.py -q
python tests/test_symptoms.py
```

## 🔬  Proof

```
 ✓ imports out of the box
 ✓ scan() detects planted secrets deterministically with a policy hash
 ✓ symptom tests pass — a planted API key is found before packaging
```

## 🧩 The rest of the stack — this is one control; the family is the moat

| the gap this package doesn't close alone | the sibling that does |
|---|---|
| sign the shipped artifact | **sf-smartseal** |
| standardize what ships | **sf-smartstandard** |
| gate the publish action | **sf-smartgate** |

Closure is a property of the **stack** (24 installable packages + `iaiso-layer0-governor`, the out-of-process Layer-0 enforcer) plus the infra you run (egress proxy, the hypervisor/KVM host) — not of any single package.

Part of the IAIso / Smart family. Apache-2.0.
