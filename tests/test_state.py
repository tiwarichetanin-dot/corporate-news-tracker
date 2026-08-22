from datetime import datetime

from tracker.models import Announcement
from tracker.state import SeenStore


def _announcement(source_id: str) -> Announcement:
    return Announcement("NSE", source_id, "Acme Ltd", "ACME", "Something happened", "", "", None, "")


def test_keys_survive_a_restart(tmp_path):
    path = tmp_path / "seen.json"
    store = SeenStore(path)
    store.add("NSE:1")
    store.save()

    assert "NSE:1" in SeenStore(path)
    assert "NSE:2" not in SeenStore(path)


def test_filter_new_drops_known_and_within_batch_duplicates(tmp_path):
    store = SeenStore(tmp_path / "seen.json")
    store.add("NSE:1")

    fresh = store.filter_new([_announcement("1"), _announcement("2"), _announcement("2")])

    assert [a.source_id for a in fresh] == ["2"]


def test_oldest_keys_are_trimmed_at_the_cap(tmp_path):
    path = tmp_path / "seen.json"
    store = SeenStore(path, max_keys=3)
    for i in range(5):
        store.add(f"NSE:{i}")
    store.save()

    reloaded = SeenStore(path, max_keys=3)
    assert len(reloaded) == 3
    assert "NSE:0" not in reloaded
    assert "NSE:4" in reloaded


def test_a_corrupt_state_file_does_not_crash_the_run(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("{not json")

    store = SeenStore(path)

    assert len(store) == 0
    store.add("NSE:1")
    store.save()
    assert "NSE:1" in SeenStore(path)
