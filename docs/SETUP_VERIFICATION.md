# EdgeFleet Clean-Setup Verification Record

This document records the clean-checkout setup verification executed for **Roadmap item 1.11**, confirming that a new contributor can clone EdgeFleet, create an isolated Python virtual environment, install locked dependencies, configure local defaults, and run all project quality checks.

---

## A. Verification Metadata

- **Verification Date (Local):** 2026-12-13 17:30 IST (UTC+05:30)
- **Repository:** `https://github.com/jlwebcraft/EdgeFleet.git`
- **Branch / Commit SHA:** `main` @ `c1d70aeea42ec8c37f158b2dd32483fe88d7cf46`
- **Operating System:** Microsoft Windows 11 Home Single Language (`10.0.26300`, 64-bit)
- **Git Version:** `git version 2.52.0.windows.1`
- **Python Version:** `Python 3.13.5` (within declared `>=3.11,<3.14` range)
- **Initial / Upgraded `pip` Version (inside `.venv`):** `25.1.1` -> `26.3.1`

---

## B. Fresh Clone

- **Temporary Clone Path:** `%TEMP%\edgefleet-clean-setup-20261213-1730\EdgeFleet`
- **Clone Command:**

```powershell
git clone https://github.com/jlwebcraft/EdgeFleet.git
```

- **Clone Exit Code:** `0`
- **Initial Clone State Verified Before Setup:**
  - `origin` remote pointed to `https://github.com/jlwebcraft/EdgeFleet.git`.
  - `HEAD` matched `refs/heads/main` at `c1d70aeea42ec8c37f158b2dd32483fe88d7cf46`.
  - `.gitattributes`, `.gitignore`, `pyproject.toml`, `requirements.lock`, and `.env.example` were present.
  - `.env`, `.venv`, `src/edgefleet.egg-info`, `.pytest_cache`, `.ruff_cache`, and `.mypy_cache` were absent (`False`).

---

## C. Environment Setup

Executed inside the fresh clone:

```powershell
python -m venv .venv
```

- **Exit Code:** `0`
- **Isolation Check (`.venv\pyvenv.cfg`):** `include-system-site-packages = false`, `version = 3.13.5`.
- **Interpreter Check (`.\.venv\Scripts\python.exe -c "import sys; print('executable:', sys.executable); print('base_prefix!=prefix:', sys.base_prefix != sys.prefix)"`):**
  - Confirmed `.venv\Scripts\python.exe` active and `base_prefix!=prefix: True`.

---

## D. Dependency Installation

Executed sequentially inside `.venv` without modifying `requirements.lock`:

| Step | Command | Exit Code | Observed Output Summary |
|---|---|---|---|
| Upgrade `pip` | `.\.venv\Scripts\python.exe -m pip install --upgrade pip` | `0` | `Successfully installed pip-26.3.1` |
| Install lockfile | `.\.venv\Scripts\python.exe -m pip install -r requirements.lock` | `0` | Installed all 16 pinned packages (`pydantic==2.14.4`, `pydantic-core==2.50.5`, `mypy==1.20.2`, `pytest==8.4.2`, `ruff==0.17.7`, `librt==0.17.0`, and transitive dependencies) |
| Install package | `.\.venv\Scripts\python.exe -m pip install --no-deps -e .` | `0` | Built editable wheel cleanly; `Successfully installed edgefleet-0.1.0` |
| Integrity check | `.\.venv\Scripts\python.exe -m pip check` | `0` | `No broken requirements found.` |

---

## E. Configuration Setup

Executed in the fresh clone using the documented safe example file:

```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "from edgefleet.config import load_settings; print(load_settings())"
```

- **`.env` Presence (`Test-Path ".env"`):** `True`
- **Git Ignore Verification (`git check-ignore -v .env`):** `.gitignore:34:.env	.env`
- **Template Tracking (`git ls-files --error-unmatch .env.example`):** `.env.example` remains tracked
- **Settings Smoke Test Output (`CONFIG_LOAD_EXIT=0`):** `env='development' log_level='INFO'`
- No secrets, passwords, API keys, or external service credentials were created or printed.

---

## F. Quality Checks (Fresh Clone `.venv`)

All checks were executed directly via the newly created `.venv\Scripts\python.exe`:

| Check | Exact Command | Exit Code | Concise Observed Output | Result |
|---|---|---|---|---|
| Ruff format | `.\.venv\Scripts\python.exe -m ruff format --check .` | `0` | `25 files already formatted` | PASS |
| Ruff lint | `.\.venv\Scripts\python.exe -m ruff check .` | `0` | `All checks passed!` | PASS |
| Mypy | `.\.venv\Scripts\python.exe -m mypy src tests` | `0` | `Success: no issues found in 4 source files` | PASS |
| Pytest | `.\.venv\Scripts\python.exe -m pytest -ra` | `0` | `28 passed in 0.22s` (`27` in `tests/test_config.py`, `1` in `tests/test_package.py`) | PASS |
| Pip check | `.\.venv\Scripts\python.exe -m pip check` | `0` | `No broken requirements found.` | PASS |

### Documentation Improvement & Candidate Overlay Verified

At commit `c1d70aeea42ec8c37f158b2dd32483fe88d7cf46`, `README.md` listed `ruff format --check .`, `ruff check .`, `mypy src tests`, and `pytest -ra` without activating `.venv` or prefixing `.\.venv\Scripts\python.exe -m`. Because the documented setup instructions invoke `.\.venv\Scripts\python.exe -m pip ...` without environment activation, `README.md` was updated in the primary workspace to specify `.\.venv\Scripts\python.exe -m ...` for all verification commands and link this verification record so an unactivated PowerShell session cannot miss `.venv` or invoke global tools.

To verify the updated contributor instructions directly against a fresh checkout, the candidate `README.md` (SHA-256 `499006F7897E444CB9364DA073913CD525F69D4577DFB6027C501F9E2B0EFB99`) was overlaid onto the fresh clone at `c1d70aeea42ec8c37f158b2dd32483fe88d7cf46`, and all setup and verification commands above were executed against that candidate workflow.

---

## G. Git Hygiene

After installing dependencies, creating `.env`, and running all quality checks in the fresh clone:

- **`git status --short`:** Shows only `M README.md` from the verified candidate documentation overlay (zero contamination from `.venv`, `.env`, caches, or egg-info).
- **`git check-ignore -v .venv .env .pytest_cache/ .ruff_cache/ .mypy_cache/ src/edgefleet/__pycache__/ src/edgefleet.egg-info/`:** Exit `0` (all 7 paths matched `.gitignore` rules).
- **`git check-ignore` on tracked files (`.env.example`, `pyproject.toml`, `requirements.lock`, `README.md`, `ROADMAP.md`, `src/edgefleet/__init__.py`, `tests/test_config.py`, `.github/workflows/ci.yml`, `.gitattributes`, `.agents/skills/gravitas/SKILL.md`, `skills-lock.json`):** Exit `1` (none ignored).

---

## H. Remote Cross-Platform CI Evidence

Separate from the local Windows clean-clone verification above, GitHub Actions workflow **EdgeFleet CI** (`.github/workflows/ci.yml`) verified commit `c1d70aeea42ec8c37f158b2dd32483fe88d7cf46` in run [`49089160362`](https://github.com/jlwebcraft/EdgeFleet/actions/runs/49089160362) (re-verified via GitHub REST API during this check):

| OS | Python | Overall Status |
|---|---|---|
| Ubuntu (`ubuntu-latest`) | `3.11` | `completed/success` |
| Ubuntu (`ubuntu-latest`) | `3.12` | `completed/success` |
| Ubuntu (`ubuntu-latest`) | `3.13` | `completed/success` |
| Windows (`windows-latest`) | `3.11` | `completed/success` |
| Windows (`windows-latest`) | `3.12` | `completed/success` |
| Windows (`windows-latest`) | `3.13` | `completed/success` |

---

## I. Known Limitations

- This verification covers the **Phase 1 Python packaging, configuration, Git hygiene, and CI foundation only**.
- The 28 passing tests cover packaging import smoke checks (`tests/test_package.py`) and safe configuration validation (`tests/test_config.py`).
- No warehouse simulation engine, autonomous robot agents, pathfinding algorithms, P2P networking, reservation protocols, ML inference, FastAPI backend, PostgreSQL, MQTT, Redis, or Next.js dashboard components are implemented yet; those remain scheduled for Phases 2–14 of [ROADMAP.md](../ROADMAP.md).
- Local clean-clone verification ran on Windows 11 with Python `3.13.5`; Python `3.11`, Python `3.12`, and Ubuntu execution are evidenced via GitHub Actions run `49089160362`.
