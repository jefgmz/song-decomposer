"""Model weights: exact files, checked before loading, and no network once they are on disk.

A model file is code-adjacent: Demucs instantiates the class named inside it, and a checkpoint is a pickle.
So both are pinned to one revision and one SHA-256, and a file that does not match is never opened. Loading
from disk first also means that analysing a song tells nobody about it.
"""

from __future__ import annotations

import hashlib
import logging
import os
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from decomposer.i18n import t

log = logging.getLogger(__name__)

HTDEMUCS_REPO = "adefossez/HTDemucs"
HTDEMUCS_REVISION = "cbc8a9b1a87023b7fd74e7b3412e6321c0eab003"
HTDEMUCS_FILES = {
    "htdemucs.yaml": "239c445d0b14454d541ad8bd9bb271c9e536d267e8a4625208744cbb2e7bb66c",
    "955717e8.safetensors": "d9fa14133cfcc034a6758923bb3a8ca9f8dfd0b582134643bbf83f72c17576dd",
}
BEAT_THIS_URL = "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/small0.ckpt"
BEAT_THIS_SHA256 = "6074be2c4d490c5f6101fcc374a1ec72ae93456e23bb6019783b849f5dc7d47b"


class TamperedWeights(RuntimeError):
    """A model file is not the one this version was tested with."""


def verify(path: Path, sha256: str) -> Path:
    with path.open("rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest()
    if got != sha256:
        raise TamperedWeights(
            t(
                "{name} is not the expected model (sha256 {h}…)",
                "{name} no es el modelo esperado (sha256 {h}…)",
                name=path.name,
                h=got[:12],
            )
        )
    return path


def _hf_file(name: str) -> Path:
    from huggingface_hub import hf_hub_download, try_to_load_from_cache

    # Not hf_hub_download(local_files_only=True), which still calls home about the environment.
    cached = try_to_load_from_cache(HTDEMUCS_REPO, name, revision=HTDEMUCS_REVISION)
    if isinstance(cached, str):
        return Path(cached)
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    args: dict[str, Any] = {
        "repo_id": HTDEMUCS_REPO,
        "filename": name,
        "revision": HTDEMUCS_REVISION,
    }
    log.info("downloading %s", name)
    return Path(hf_hub_download(**args))


def fetch(demucs: bool = True) -> list[Path]:
    """Download what is missing and say where the models are. The analysis itself has no network
    (core/sandbox.py), so this runs before, in the process that does not open the user's file.
    """
    import importlib.util

    places = [beat_this_checkpoint().parent]
    if demucs and importlib.util.find_spec("demucs.hf") is not None:
        from huggingface_hub.constants import HF_HUB_CACHE

        # The folder has links to the files, which Hugging Face may share between models.
        places += [_hf_file(name).resolve() for name in HTDEMUCS_FILES]
        places.append(Path(HF_HUB_CACHE) / ("models--" + HTDEMUCS_REPO.replace("/", "--")))
    return places


def load_demucs(name: str = "htdemucs") -> Any:
    try:
        from demucs.hf import load_safetensors_model
    except (
        ImportError
    ):  # demucs 4.0 (Docker): fetches from Meta and checks the hash in the file name
        from demucs.pretrained import get_model

        return get_model(name)
    if name != "htdemucs":
        raise ValueError(
            t(
                "Demucs model without a known hash: {name}",
                "modelo de Demucs sin hash conocido: {name}",
                name=name,
            )
        )
    import yaml
    from demucs.apply import BagOfModels

    files = {f: verify(_hf_file(f), sha) for f, sha in HTDEMUCS_FILES.items()}
    bag = yaml.safe_load(files["htdemucs.yaml"].read_text())
    models = [load_safetensors_model(files[f"{sig}.safetensors"]) for sig in bag["models"]]
    return BagOfModels(models, bag.get("weights"), bag.get("segment"))


def beat_this_checkpoint() -> Path:
    import torch

    path = Path(torch.hub.get_dir()) / "checkpoints" / "beat_this-small0.ckpt"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            with urllib.request.urlopen(BEAT_THIS_URL, timeout=30) as r:  # noqa: S310 (fixed https URL)
                tmp.write_bytes(r.read(64 << 20))
            verify(tmp, BEAT_THIS_SHA256)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return verify(path, BEAT_THIS_SHA256)
