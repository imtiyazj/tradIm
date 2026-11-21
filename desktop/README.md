# tradIm for macOS

The whole of tradIm in one app: it runs the Python backend (with its
scheduler and SQLite database) as a child process per profile, serves the
dashboard from it, and shows it in a native window.

- **Paper and Live profiles** (⌘1 / ⌘2), each with its own Alpaca keys,
  backend, database and web session. Switching is instant.
- **Keys in the Keychain**, entered in Settings. They're handed to the backend
  as environment variables and never written to disk.
- **Local only:** each backend listens on 127.0.0.1 (47311 paper, 47312 live)
  and needs a random per-launch token, which only the app's web view gets. Both
  run inside the app sandbox.
- **Always available:** closing the window keeps tradIm, its scheduled jobs
  and the menu bar status (equity + day change) running. Optional *keep on
  top* (⌥⌘T) and *open at login*.
- **PAPER / LIVE badge** from the backend's `/health`; a red banner whenever
  the account in view is live.

## Build and install

Requires Xcode, `brew install xcodegen python@3.13`, and Node.

```bash
./desktop/build.sh               # everything, installs to /Applications, launches
./desktop/build.sh --no-install  # build only
./desktop/build.sh --app-only    # reuse the last backend/dashboard build
```

`build-backend.sh` freezes the backend with PyInstaller and exports the
dashboard into `build/payload/`; `build.sh` builds the Swift app, copies the
payload into `Contents/Resources/`, and signs everything with your Apple
Development identity (ad hoc if there isn't one). The app isn't notarized.

Keychain items remember the signing identity, so rebuilds don't prompt. With
ad-hoc signing every rebuild is a new identity, and macOS asks once per item
whether the new build may read it: choose *Always Allow*.

## Where things are

Inside the app's sandbox container (`~/Library/Containers/com.imtiyaz.tradim/Data/`):

- `Library/Application Support/tradIm/<profile>/tradim.db`: the databases (Settings → Show Data Folder)
- `Library/Logs/tradIm/<profile>.log`: backend logs (Settings → Show Backend Log)
