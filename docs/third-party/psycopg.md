# psycopg 3 (PostgreSQL driver)

BeanLog's PostgreSQL support (Phase 7B) uses **psycopg 3.3.9**, installed from PyPI
as two packages pinned in `backend/requirements.txt`:

| Package | Version | License | Source |
|---|---|---|---|
| `psycopg` | 3.3.9 | LGPL-3.0-only | https://github.com/psycopg/psycopg |
| `psycopg-binary` | 3.3.9 | LGPL-3.0-only | https://github.com/psycopg/psycopg |

BeanLog uses psycopg unmodified, as a separately installed library loaded at run time
(dynamic linking through the Python import system). The LGPL-3.0 text is distributed
with the package (`LICENSE.txt` in its `.dist-info` directory, present in the image)
and is available at https://www.gnu.org/licenses/lgpl-3.0.html. Users may replace
the library with a modified version: it is a plain `pip install` of the pinned
packages, and source for the exact version is published at the repository above
(tag `3.3.9`).

## Libraries bundled by `psycopg-binary`

The binary wheel ships its own copies of these C libraries (read from the installed
wheels' file lists: the macOS development wheel and the Linux wheel inside the built
image, whose libpq reports version 18.0.6):

| Library | Project | License |
|---|---|---|
| libpq | PostgreSQL | PostgreSQL License (BSD-style) |
| libssl, libcrypto | OpenSSL 3 | Apache-2.0 |
| libgssapi_krb5, libkrb5, libk5crypto, libkrb5support, libcom_err | MIT Kerberos | MIT (krb5 NOTICE) |
| libldap, liblber | OpenLDAP | OpenLDAP Public License 2.8 |
| libsasl2 (Linux wheel) | Cyrus SASL | BSD-style (CMU) |
| libcrypt (Linux wheel) | libxcrypt | LGPL-2.1-or-later |
| libkeyutils (Linux wheel) | keyutils | LGPL-2.1-or-later |

Their license texts are included in the wheel by the psycopg project.

## Integrity

Versions were chosen and verified on 2026-12-09 (3.3.9: uploaded 2026-11-12; 3.3.10,
uploaded 2026-12-08, was considered too new). Wheel SHA-256 digests were checked against
PyPI's published digests before installation:

| Wheel | SHA-256 |
|---|---|
| psycopg-3.3.9-py3-none-any | `d2d7d04a1ce6dab4f5b27316bea3b52585cafa2f2d631e5b09dd69823f5c26f6` |
| psycopg_binary-3.3.9 cp310 macOS arm64 (development) | `509affcdeeafd86077bdf037aa40e809989b935708e902613cd67f317c55fec6` |
| psycopg_binary-3.3.9 cp312 manylinux aarch64 (image; re-checked inside the built image) | `b081348d8992af26e9b252f04876c286428418a6b7845d8d4caae2044b259668` |
| psycopg_binary-3.3.9 cp312 manylinux x86_64 (image) | `a99f0b9a19ed7a56bf5d6776456b8f15f5364db8853b0f5d184db394a45c391d` |

The only new transitive dependency is `typing-extensions>=4.6`, already pinned
(4.16.0). `pip check` is clean.
