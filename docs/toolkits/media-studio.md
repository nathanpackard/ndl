# media-studio toolkit: notes for the coding assistant

Making pictures, video and sound with the models on the host computer. The models run outside the app (and outside its VM); the app asks for
jobs by words, numbers and file ids, and reads what was made a piece at a time. A pinned copy: never edit it; Bugalug upgrades it.

## Server

```python
from .toolkits.media_studio import router
from .toolkits.media_studio.gateway_media import GatewayMedia

app.include_router(router(engine=GatewayMedia()))        # /api/media, through the gateway the app was started with (BUGALUG_AI_URL)
```

No gateway, or a host without media: the page shows nothing and every route says "There is no media service here." (503).

## Page

```tsx
import { MediaStudio, Preview } from "@toolkits/media-studio";
<MediaStudio />                       // the whole panel: make, jobs, what is kept
<Preview id={fileId} kind="video" />  // one file played (a picture, a video or a sound), streamed with ranges
```

`mediaApi` is the typed client (`/api/media/jobs`, `/files`, …) for an app that wants its own screens; `fileUrl(id)` is where a file is read.
A film-making app puts its own screens (story, shots, review) around this and asks for the jobs it needs; planning stays in the app.

## What the host offers (a job is `kind`, `model`, `prompt`, `settings`, `inputs`)

Kinds: `image`, `image-edit`, `video`, `animate`, `continue`, `assemble`, `music`, `speech`, `foley`. Which models exist is whatever the host
computer has: read `GET /api/media` (each model's limits, the files it takes, and whether it needs a prompt), never assume one.
Files are artifacts named by id: uploads, and every finished job's result (the job's id). A later job takes them in `inputs`, so a long film is
made of pieces that never pass through the app. Putting clips together (`assemble`: `join`, `trim`, `frame`, `frames`, `probe`, `mix`) takes numbers and ids only. `probe` makes a small JSON file (kind `data`: seconds, fps, frames, has_audio, width, height); `frames` takes `at`, 1 to 8 seconds, and makes one PNG for each: the job's `outputs` are their ids in order.

## Speech, words and copied voices

`speech` jobs: Kokoro's voices (`voice` setting, narration of any length) or `chatterbox-turbo` speaking in a copied voice (a saved voice's id as the
input). `transcribe` jobs (Whisper) take audio or video and make text or subtitles. A copied voice is made from a recording of 6 to 60 seconds with the
agreement of the person it belongs to: the panel asks for it and the host records it. It is off unless the creator turned it on (`voices`); never
turn it on for a creator, and never save a voice yourself without that person's agreement.

## The creator's choices

`bugalug.json` → `toolkits.media-studio.answers`: `kinds` (what may be made), `voices` (copy a voice from a recording: off unless yes) and `user_can` (bring in files, stop a job, delete). Unanswered:
everything except copying voices. The server refuses what is fixed and the panel leaves the control out; wire nothing in the app's own code to bypass this.

- Don't send a person's pictures or sound anywhere except through this toolkit; the host keeps them per app, up to a limit.
- Delete what isn't needed: an app's media on the host is capped, and past the cap new jobs and uploads are refused.
