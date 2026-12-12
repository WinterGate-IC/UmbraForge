# UmbraForge 0.1.8

A stability, editing and update-flow release.

## Downloads

| File | What it is |
|---|---|
| `UmbraForge-Setup-0.1.8.exe` | Offline per-user installer. Creates Desktop and Start Menu shortcuts, registers UmbraForge in Apps & features and App Paths, and includes a per-user uninstaller. |
| `UmbraForge-0.1.8-windows-x64.zip` | Portable package. Unzip and run `UmbraForge.exe`. |
| `UmbraForge-0.1.8-SHA256SUMS.txt` | SHA-256 checksums for both downloads. |

## Highlights

- **Safe in-app updater** — Help → Check for updates reads the GitHub release,
  shows the notes, downloads the installer to your Downloads folder, requires a
  published SHA-256, refuses a mismatched file, and only runs the installer
  after explicit confirmation.
- **Saves no longer freeze the window** — rendering, encoding and writing run
  on a worker thread with a modal progress dialog.
- **Text spacing** — letter/tracking controls in the text inspector, saved in
  the project and honoured by the renderer.
- **Background image fit and opacity** — cover/contain/stretch/fill controls for
  image backgrounds, with live preview.
- **Custom background builder** — start a custom image background from the
  inspector without leaving the app.
- **New background presets** across Warm, Cool, Minimal, Tech, Retro and Nature.
- **Hard render-memory cap** — 64 MP / 28% of available RAM, with a clear error
  instead of an out-of-memory crash.
- **Installer registration** — Desktop and Start Menu shortcuts, uninstall
  entry, App Paths and a shell refresh so Windows search and Apps & features
  see UmbraForge.
- **Compact project saves** — layer/background JSON is written compactly.

## Verify

```text
certutil -hashfile UmbraForge-Setup-0.1.8.exe SHA256
certutil -hashfile UmbraForge-0.1.8-windows-x64.zip SHA256
```

Compare against `UmbraForge-0.1.8-SHA256SUMS.txt`.

## Notes

- Editable projects remain in `%USERPROFILE%\Documents\UmbraForge`; installing
  or updating does not touch them.
- The installer is per-user and needs no admin rights.
- The updater is manual: it never downloads or runs anything in the background.
