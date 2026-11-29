# Bundled fonts

The frontend self-hosts two variable fonts through Fontsource npm packages. Both are licensed under the **SIL Open Font License 1.1**; the full license text ships inside each package (`LICENSE`) in `frontend/node_modules/`, and the font files are copied into `frontend/dist/assets/` by the build.

| Font | Package (pinned) | Upstream | Copyright |
|---|---|---|---|
| Instrument Sans | `@fontsource-variable/instrument-sans@5.3.0` | github.com/Instrument/instrument-sans | The Instrument Sans Project Authors |
| Source Serif 4 | `@fontsource-variable/source-serif-4@5.3.1` | github.com/adobe-fonts/source-serif | Adobe, with Reserved Font Name "Source" |

OFL terms relevant here: the fonts may be bundled and redistributed with the application; they may not be sold on their own; modified versions must not use the reserved font names. If the application is ever distributed outside this machine (Phase 6 platform work), include the two `LICENSE` files alongside the built assets.
