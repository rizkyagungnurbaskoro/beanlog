# Bundled fonts

The frontend self-hosts one variable font (weight and width axes) through a Fontsource npm package. It is licensed under the **SIL Open Font License 1.1**; the font files are copied into `frontend/dist/assets/` by the build. The full license text is vendored unmodified into `frontend/public/third-party/licenses/` and shipped in the built image at `/third-party/licenses/archivo.OFL.txt`. `frontend/public/third-party/NOTICES.md` lists every bundled third-party component and its license.

| Font | Package (pinned) | Upstream | Copyright |
|---|---|---|---|
| Archivo | `@fontsource-variable/archivo@5.3.1` | github.com/Omnibus-Type/Archivo | The Archivo Project Authors |

OFL terms relevant here: the fonts may be bundled and redistributed with the application; they may not be sold on their own; modified versions must not use the reserved font names. If the application is ever distributed outside this machine (Phase 6 platform work), include the `LICENSE` file alongside the built assets.
