# ADR-0005: Security of the local app

- Status: accepted
- Date: 2026-12-20

## What is protected, and from whom

The library holds unreleased music. The app runs on the producer's computer and answers only there, without asking for anything; if it
is opened to the local network, it asks for a key. It protects against:

| Threat | Defence |
|---|---|
| Another web page open in the same browser | `api/guard.py`: the API only serves its own page (`Sec-Fetch-Site`, `Origin`) and only when called via `localhost` or an IP (DNS rebinding) |
| A malicious audio or MIDI file | Each analysis runs in its own process. m4a/aac: the signature is checked, the format is pinned and ffmpeg can only read that one file (a disguised playlist opens nothing). Limits on size (400 MB, MIDI 1 MB), duration (20 min), sample rate (192 kHz) and channels (2) before decoding, and on time (45 min) |
| An exploitable bug in the decoder | The process that opens the file is confined before opening it (`core/sandbox.py`): no network, no reading other tracks or the rest of the disk; it only writes its result and, on the Mac, can only launch the m4a converter. macOS: Seatbelt. Linux: Landlock and seccomp. In addition, in Docker: unprivileged user, no capabilities, read-only file system, writes only to `/data` and its own cache, with limited memory |
| Other devices on the local network | Only if opened with `--host 0.0.0.0`, and then always with a key (`api/access.py`): 12 random characters on every start, or `DECOMPOSER_ACCESS_KEY`. It is exchanged once for an `HttpOnly`, `SameSite=Strict` cookie valid for 30 days; after 8 failed attempts you have to wait a minute |
| A tampered cache | The cache is `pickle`, which can execute code when read. `SafeUnpickler` (`core/cache.py`) only rebuilds analyzer results and numpy arrays; anything else is rejected and deleted |
| A tampered model or dependency | Models pinned by revision and SHA-256 (`core/weights.py`). Hashed dependencies: `uv.lock`, `package-lock.json` and `docker/requirements.txt`. Base images by digest |
| Malicious text in file names | Cleaned on upload. The UI does not insert HTML and there is a strict Content-Security-Policy, with no inline styles or scripts |
| Other users of the same computer | Analyses and temporary files are private (0700). The app only touches what it created in the data folder |

## Privacy

The audio never leaves the computer. The app's only network connection is downloading the two models the first time (Hugging
Face and JKU Linz); after that it does not use the network. In Docker the models already ship in the image.

## One app per library

Docker and the native app share `./data`. If both are opened at once, the second one does not start (`api/lock.py`): they would analyse
the same tracks and overwrite each other's files.

## What it does not cover

- **The local network is not encrypted** (HTTP): whoever controls that network can see the traffic, key included. Use it only on a
  trusted network, and never open it to the internet.
- The macOS confinement uses `sandbox_init`, which Apple marks as deprecated even though its own programs depend on it. It allows by
  default and denies what is dangerous, because the GPU needs system services that change between versions. If it ever stops existing,
  the analysis carries on and the terminal warns about it. `DECOMPOSER_SANDBOX=0` turns it off.
- On Linux, threads that numpy created before confinement are not covered by Landlock (they are by seccomp).
- The `decomposer analyze` command is not confined: for files of doubtful origin, use the app.
- The cache lives outside `./data`, which Docker and the native app share: each one has its own.
- The SaaS needs accounts, per-user isolation, usage limits and its own review.

## Review of 2026-12-20

Independent review with attack tests. It found no way for a web page to read or change the library. It found, and
these were fixed with tests: a 172-byte WAV that requested gigabytes, an m4a that could fill the disk, a MIDI file that blocked the app for 46 s,
models that could execute code if someone tampered with them, and a startup routine that deleted a `tmp` folder it did not own.

Afterwards, what had been left open was closed: confinement of the analysis on the Mac, the key for the local network, the cache that could
execute code, and fuzzing (`tests/fuzz_decoders.py`: 25,697 randomly corrupted files, no unexpected crash or hang).
Still to do: testing the CSP in Safari and Firefox.

## Maintenance

- `make audit` looks for known vulnerabilities in Python, Docker and npm. Run it before publishing an image.
- `make docker-lock` updates the image's versions. The base image digests are changed by hand in the Dockerfile.
- `tests/test_security.py`, `test_sandbox.py`, `test_access.py` and `test_cache_safety.py` pin down what is in this table. If one fails,
  the test is not relaxed.
