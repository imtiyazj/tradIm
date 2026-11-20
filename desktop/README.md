# tradIm for macOS

A native Mac app that hosts the Railway dashboards for both environments, so
every web feature works the same here.

- **Staging / Production switcher** (⌘1 / ⌘2). Each environment keeps its own
  sign-in and page state, and switching is instant.
- **PAPER / LIVE badge** read from the backend's `/health`. A red banner shows
  whenever the account in view is live.
- **Always available:** closing the window keeps tradIm running in the menu
  bar, with equity and day change for each environment. Optional *keep on
  top* (⌥⌘T) and *open at login*.

## Build and install

Requires Xcode and `brew install xcodegen`.

```bash
./desktop/build.sh            # builds Release, installs to /Applications, launches
./desktop/build.sh --no-install
```

On first launch, paste each environment's **frontend** Railway URL. The
backend URL is found automatically from the dashboard's `tradim-api-url` meta
tag, so the frontend needs a deploy that includes that tag. Until then, enter
the backend URL by hand in Settings.

The app is ad-hoc signed for this Mac only and isn't notarized.
