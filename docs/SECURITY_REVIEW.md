# Security Review — Research Room 0.10.0

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
**Date:** 2026-12-01 · **Scope:** the application code, configuration, container image and operational tooling. Spec reference: §10.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
## Method

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Check | Tool / approach | Result |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
|---|---|---|

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Known-vulnerable dependencies | `pip-audit` on all 65 installed packages (exact versions) | **No known vulnerabilities** |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Static security analysis | `bandit` over all application code | 3 findings → all resolved (below); **clean** |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Undefined names / dead imports | `pyflakes` | Clean |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| HTML injection (`unsafe_allow_html`) | Manual review of every raw-HTML call site | 1 unescaped provider-supplied value → fixed |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Secrets in repository and image | Scan for API-key material; inspection of image contents | 1 partial key prefix in a test → removed; image holds no `.env`, secrets, database or uploads |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Authorization | Registry test of all 30 guarded write operations; deny-by-default test | Pass |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| SQL injection | All queries use SQLAlchemy with bound parameters; search escapes `LIKE` wildcards | Tests with `%`, `_` and `' OR 1=1 --` |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Database | Full test suite run on PostgreSQL 16 | 370 pass, 2 skipped (no `pg_dump` on the host machine; verified in the image) |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
## Findings and resolutions

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
1. **bandit B608 (medium, low confidence): SQL built from a string** in `ops/data_migration.py`, where ID sequences are reset.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
   - **Assessment:** table names come from the application's own metadata, not from users, so this is a false positive in practice.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
   - **Fix:** identifiers are now quoted through the database driver, and the table name passes as a bound parameter to `pg_get_serial_sequence`.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
2. **bandit B404 / B603 (low): `subprocess`** in `ops/backup.py`.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
   - **Assessment:** it runs `pg_dump` with a fixed list of arguments and no shell, built from server configuration only.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
   - **Fix:** `pg_dump` is now called by absolute path (so `PATH` can't be hijacked), and the password goes through `PGPASSWORD`, never the arguments. A test checks that the password isn't in the arguments.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
3. **Unescaped HTML: the AI model name** shown in the research-plan header (`app_pages/research_studio.py`) came from the provider response and wasn't escaped. **Fixed.**

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
4. **Partial secret in source.** A redaction test used a fake key that began with the first 9 characters of the real Groq key. It was replaced with an obviously fake value, generated caches were cleared, and the project and image were rescanned: key material is now only in the git-ignored `.env`.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
5. **Error details shown to users.** Streamlit shows full tracebacks by default. The production image sets `STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=type`, so users see generic messages and the logs keep the details.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
6. **Secrets in logs.** A redaction filter now masks provider keys, bearer tokens, `key=value` secrets and URL passwords in every log record, including tracebacks. It is tested.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
## Controls in place

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Authentication:** OpenID Connect through Streamlit (`st.login`). There is no custom password storage, as spec §04 requires. Local mode is refused in production.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Authorization:** roles assigned by admins, enforced in the service layer, deny by default. Owner-only management of admins and owners. The last owner is protected.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Audit:** actor-stamped entries for every write, viewable by admins.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Input handling:**

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
  - Uploads are type-checked by content, size-limited, page-limited and zip-bomb guarded.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
  - Filenames are never used as paths; files are content-addressed and written with mode 600.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
  - All displayed text is HTML-escaped, and search highlighting runs on raw text.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Cross-site request and cross-origin protection:** set explicitly in `.streamlit/config.toml`.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Secrets:** environment variables or `secrets.toml`, both git-ignored and docker-ignored. Keys are never shown in the UI. Provider requests use `store=false`.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Data protection:**

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
  - Backups have mode 700 and 600 with checksums, and the archive is checked for unsafe paths.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
  - Prompt and output text are not stored in usage logs.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Cost control:** daily AI token and cost caps, checked before each call.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
- **Container:** non-root user, minimal context (`.dockerignore`), a health check, and a pre-flight check that refuses to start on any failure.

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
## Residual risks and recommendations

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.


> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Risk | Recommendation |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
|---|---|

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| The OIDC sign-in path hasn't been exercised with a real provider (CF-16) | Test sign-in, sign-out and a deactivated user in staging before go-live |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| All members can read all research (no per-research privacy, CF-15) | Grant access only to people who should see the whole workspace |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Untrusted PDF/DOCX parsing runs in the app process | For external or untrusted uploaders, run extraction in an isolated worker (CF-13) |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Copyrighted full texts are stored in the workspace | Keep storage private; get legal guidance before sharing or production use (spec §05.11, §10.8) |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| The AI provider key was shared in a chat transcript during development | **Rotate the Groq key before production** |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| The spend cap is soft: one in-flight call can exceed it | Set the cap with headroom |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
| Dependencies change | Rerun `pip-audit -r requirements.lock` monthly, and before each release |

> **Note (0.18.0):** this review was written for the Streamlit app, which has since been retired (git tag `streamlit-final`). Findings about Streamlit pages, `st.login`, `.streamlit/config.toml` and Streamlit's error display are historical. Sign-in is now Supabase Auth tokens verified by the API (`api/auth.py`); the service-layer permission checks, evidence rules, secret handling and logging described here are unchanged.
