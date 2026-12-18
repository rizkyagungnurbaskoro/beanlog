# Bundled fonts

The frontend self-hosts two variable fonts through Fontsource npm packages. Both are licensed under the **SIL Open Font License 1.1**; the font files are copied into `frontend/dist/assets/` by the build. The full license texts are vendored unmodified into `frontend/public/third-party/licenses/` and shipped in the built image at `/third-party/licenses/instrument-sans.OFL.txt` and `/third-party/licenses/source-serif-4.OFL.txt`. `frontend/public/third-party/NOTICES.md` lists every bundled third-party component and its license.

| Font | Package (pinned) | Upstream | Copyright |
|---|---|---|---|
| Instrument Sans | `@fontsource-variable/instrument-sans@5.3.0` | github.com/Instrument/instrument-sans | The Instrument Sans Project Authors |
| Source Serif 4 | `@fontsource-variable/source-serif-4@5.3.1` | github.com/adobe-fonts/source-serif | Adobe, with Reserved Font Name "Source" |

OFL terms relevant here: the fonts may be bundled and redistributed with the application; they may not be sold on their own; modified versions must not use the reserved font names. If the application is ever distributed outside this machine (Phase 6 platform work), include the two `LICENSE` files alongside the built assets.
