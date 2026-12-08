"""Independent filesystem boundary for the fictional extracted-text mirror."""

import uuid
from pathlib import Path

import pytest

from app.resume_import.exceptions import StorageError
from app.resume_import.storage import ResumeStorage


def test_real_mirror_key_read_and_close(tmp_path: Path) -> None:
    storage = ResumeStorage(tmp_path / "storage")
    profile, document = uuid.UUID(int=1), uuid.UUID(int=2)
    key = storage.write_extracted_text(
        profile_id=profile, document_id=document, text="Experiência fictícia em Python."
    )
    assert (
        storage.owned_extracted_key(storage_key=key, profile_id=profile, document_id=document)
        == key
    )
    assert (
        storage.owned_extracted_key(
            storage_key=key, profile_id=uuid.UUID(int=3), document_id=document
        )
        is None
    )
    with storage.open_file(key) as handle:
        assert handle.read().decode("utf-8") == "Experiência fictícia em Python."
    assert handle.closed
    storage.resolve(key).unlink()
    with pytest.raises(StorageError), storage.open_file(key):
        pass
