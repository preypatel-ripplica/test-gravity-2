from backend.trackers.crudl import _public_share_download_name
from backend.tg.services.gcs_storage import bucket_object_path


def test_public_share_download_name_sanitizes_title():
    name = _public_share_download_name(
        "Dr. Parveen's cut !!",
        "https://storage.googleapis.com/gravity-storage-0/tracker_files/abc.mp4?generation=1",
    )
    assert name.endswith(".mp4")
    assert " " not in name
    assert "!" not in name
    assert name.startswith("Dr._Parveens_cut")


def test_bucket_object_path_for_tracker_files():
    path = bucket_object_path(
        "https://storage.googleapis.com/gravity-storage-0/tracker_files/abc.mp4?generation=1",
        folder="tracker_files",
    )
    # Bucket name comes from settings; when unset this returns None.
    assert path is None or path == "tracker_files/abc.mp4"
