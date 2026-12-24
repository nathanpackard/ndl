# contexts toolkit: notes for the coding assistant

Each user's own workspaces in the app (a book, a project), and Save & History for each. A pinned copy:
never edit it; Bugalug upgrades it.

- **Server:** make one `Library(app_id, folder=..., starter=..., noun=...)` from the manifest's answers
  (`toolkits.contexts.answers`) and mount `library_router(lib, current=...)` (`/api/contexts`) and
  `history_router(lambda: History(context, paths=..., bookkeeping=...))` (`/api/history`). `current` returns
  the context the app is working on (`app.state.context`).
- **Sharing:** mount `sharing_router(lambda id: Sharing(folder, leave_out=(...)), busy=...)` (`/api/sharing`)
  and put `useSharingPane({id, noun, onChanged, intro})` in the app's
  `panes` (or show `<SharePanel />`). It checks by itself and tells the person what to do. It does send, get, and the choose-what-to-keep screen; `clone()` brings in a
  project someone shared, `folders()` is for choosing one. Never run git for this yourself.
  Sharing saves everything first; an app where the person saves deliberately passes `auto_save=False`. A server
  that isn't FastAPI calls `Sharing`'s `status`, `connect`, `send`, `get` and `resolve` itself.
- **The app gets its context only from Bugalug** (`--context`). To work on another one, the page calls
  `/api/contexts/open`: under Bugalug the reply has a `redirect` (Bugalug restarts the app on it); on its
  own, the app's `switch(path)` is called. Never look for contexts on disk yourself.
- **Web:** `<ContextLibrary />` is the "My <noun>s" page (new, add existing, open, rename, new version,
  duplicate, archive, trash). `<HistoryPanel />` is Save & History (what's unsaved, save, versions, what
  changed, undo, restore, discard).
- `History(paths=...)`: list what belongs to the context's content; `bookkeeping=` the app's own records
  (logs, the backlog) so the person's view can leave them out; `restorable=` what "restore" puts back.
- The context's own data never goes in the app's repository, and the app's code never goes in a context.
- App-specific settings for a context go in its manifest (`<folder>/context.json`) under the app's own
  keys; the toolkit only reads and writes app, title, subtitle and author.

- **Send after saving:** pass `after_save=lambda: Sharing(context, folder=<manifest folder>)` to `history_router` (or call
  `Sharing.after_save()` after your own save). It's the person's choice (Share panel switch), default off, stored in
  `<folder>/state/sharing.json` on their computer, never in the project's history. Never push on your own.

## GitHub sign-in

Shown in the sharing panel once this computer has a client id (`"github_client_id"` in ~/.bugalug/settings.json).
Register it once: github.com → Settings → Developer settings → OAuth Apps → New OAuth App, tick "Enable Device
Flow", copy the Client ID (no secret is needed). The sign-in can reach all the person's repositories.
