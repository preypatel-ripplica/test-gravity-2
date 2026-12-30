"""Publish helpers use fake folders only. They never call GPT, WhatsApp, or live hosts."""

from pathlib import Path

import pytest

from backend.website_build.cloudflare_publish import pages_asset_hash, pages_preview_url
from backend.website_build.github_repo import (
    PublishError,
    assert_no_project_secrets,
    copy_site_files,
    write_readme,
)
from backend.website_build.publish import publish_site
from backend.website_build.site_names import hints_from_site, preferred_slug, slug_candidates, slug_from_website


def test_hosting_platform_does_not_become_the_site_name():
    assert slug_from_website("https://bhumika-clinic.vercel.app") == "bhumika-clinic"
    assert slug_from_website("https://northwind-clinic.netlify.app/about") == "northwind-clinic"
    assert slug_from_website("https://vercel.app") == ""
    assert preferred_slug(
        website_url="https://bhumika-clinic.vercel.app",
        doctor_name="Dr. Ummed Kumar Meena",
    ) == "bhumika-clinic"
    assert preferred_slug(website_url="https://vercel.app", listing_name="Shree Bhumika Clinic") == "shree-bhumika-clinic"
    assert "vercel" not in slug_candidates(website_url="https://bhumika-clinic.vercel.app", doctor_name="Dr Ummed")


def test_preview_url_uses_the_hostname_cloudflare_assigned():
    assert pages_preview_url("bhumika-clinic", {"subdomain": "bhumika-clinic.pages.dev"}) == "https://bhumika-clinic.pages.dev/"
    assert pages_preview_url("vercel", {"subdomain": "vercel-c9v.pages.dev"}) == "https://vercel-c9v.pages.dev/"
    assert pages_preview_url("northwindclinic") == "https://northwindclinic.pages.dev/"


def test_website_name_is_preferred():
    assert slug_from_website("https://hip-and-knee-center.pages.dev/") == "hip-and-knee-center"
    assert slug_from_website("https://www.hipandkneecenter.in/about") == "hipandkneecenter"
    assert preferred_slug(
        website_url="https://hip-and-knee-center.pages.dev/",
        listing_name="Dr. Anuj Singh's Hip & Knee Centre",
        doctor_name="Dr. Anuj Singh",
    ) == "hip-and-knee-center"


def test_gmb_name_is_used_when_website_is_missing():
    assert preferred_slug(
        listing_name="Northwind Clinic",
        doctor_name="Dr. Anuj Singh",
    ) == "northwind-clinic"


def test_doctor_name_is_used_when_website_and_gmb_are_missing():
    assert preferred_slug(doctor_name="Dr. Anuj Singh") == "dr-anuj-singh"


def test_collision_candidates_stay_short():
    names = slug_candidates(
        website_url="https://hip-and-knee-center.pages.dev/",
        doctor_name="Dr. Anuj Singh",
    )
    assert names[0] == "hip-and-knee-center"
    assert "hip-and-knee-center-singh" in names
    assert "dr-anuj-singh" in names
    assert "dr-anuj" in names
    assert "dr-anuj-singh-singh" not in names


def test_site_hints_read_previous_website_from_site_info(tmp_path):
    (tmp_path / "index.html").write_text("<html><title>Fallback</title></html>", encoding="utf-8")
    (tmp_path / "site-info.json").write_text(
        '{"source_urls": ["https://hip-and-knee-center.pages.dev/"], "facts": {"name": "Dr. Anuj Singh", "clinic": "Dr. Anuj Singh\'s Hip & Knee Centre"}}',
        encoding="utf-8",
    )
    hints = hints_from_site(tmp_path)
    assert hints["website_url"] == "https://hip-and-knee-center.pages.dev/"
    assert preferred_slug(**{key: hints[key] for key in ("website_url", "listing_name", "doctor_name")}) == "hip-and-knee-center"


def test_copy_site_files_keeps_html_and_images(tmp_path):
    source = tmp_path / "source"
    images = source / "images"
    images.mkdir(parents=True)
    (source / "index.html").write_text("<html>Home</html>", encoding="utf-8")
    (source / "about.html").write_text("<html>About</html>", encoding="utf-8")
    (images / "logo.jpeg").write_bytes(b"logo")
    (source / "usage.json").write_text("{}", encoding="utf-8")
    (source / "raw-response.txt").write_text("secret", encoding="utf-8")
    (source / ".env").write_text("GITHUB_TOKEN=abc", encoding="utf-8")
    (source / "screenshots").mkdir()
    dest = tmp_path / "dest"
    copied = copy_site_files(source, dest)
    assert "index.html" in copied
    assert "images" in copied
    assert (dest / "images" / "logo.jpeg").read_bytes() == b"logo"
    assert not (dest / "usage.json").exists()
    assert not (dest / "raw-response.txt").exists()
    assert not (dest / ".env").exists()
    assert not (dest / "screenshots").exists()


def test_copy_refuses_to_publish_the_build_folder_in_place(tmp_path):
    (tmp_path / "index.html").write_text("<html>Home</html>", encoding="utf-8")
    (tmp_path / "prompt.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PublishError, match="clean folder"):
        copy_site_files(tmp_path, tmp_path)


def test_secret_scan_rejects_project_credentials(tmp_path):
    (tmp_path / "index.html").write_text("<html>Home</html>", encoding="utf-8")
    (tmp_path / "leak.html").write_text("CLOUDFLARE_API_TOKEN=abc", encoding="utf-8")
    with pytest.raises(PublishError):
        assert_no_project_secrets(tmp_path)


def test_readme_includes_preview_url(tmp_path):
    write_readme(
        tmp_path,
        site_name="Dr. Anuj Singh",
        preview_url="https://hip-and-knee-center.pages.dev/",
    )
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "Dr. Anuj Singh" in text
    assert "https://hip-and-knee-center.pages.dev/" in text
    assert "wlead" not in text


def test_pages_asset_hash_matches_cloudflare_example():
    assert pages_asset_hash(b"Hello, World!", "hello.txt") == "7d210d8a1c7bde2e87e5d0e0a8d701ba"


def test_publish_site_returns_repo_and_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path / "previews"))
    source = tmp_path / "site"
    source.mkdir()
    (source / "index.html").write_text("<html><title>Northwind Clinic | Jaipur</title>Home</html>", encoding="utf-8")
    (source / "site-info.json").write_text(
        '{"source_urls": ["https://northwindclinic.in/"], "facts": {"name": "Northwind Clinic"}}',
        encoding="utf-8",
    )

    def fake_repo(lead_id, site_dir, work_dir=None, preview_url="", site_name="", repo=""):
        assert (Path(site_dir) / "index.html").is_file()
        assert repo == "northwindclinic"
        return {
            "repo": repo,
            "repo_url": f"https://github.com/example/{repo}",
        }

    def fake_pages(lead_id, site_dir, project=""):
        assert project == "northwindclinic"
        return {
            "project": project,
            "preview_url": "https://northwindclinic.pages.dev/",
        }

    monkeypatch.setattr("backend.website_build.publish.publish_repo", fake_repo)
    monkeypatch.setattr("backend.website_build.publish.publish_pages", fake_pages)
    monkeypatch.setattr("backend.website_build.publish.choose_publish_slug", lambda hints: "northwindclinic")
    result = publish_site("wlead:anuj", source)
    assert result["ok"] is True
    assert result["project"] == "northwindclinic"
    assert result["repo_url"].endswith("/northwindclinic")
    assert result["preview_url"] == "https://northwindclinic.pages.dev/"
    readme = Path(tmp_path, "previews", "wlead_anuj", "site", "README.md").read_text(encoding="utf-8")
    assert "https://northwindclinic.pages.dev/" in readme
    assert "wlead" not in readme
    assert not Path(tmp_path, "previews", "wlead_anuj", "site", "prompt.json").exists()


def test_publish_copies_html_and_leaves_gpt_files_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSITE_PREVIEW_DIR", str(tmp_path / "previews"))
    source = tmp_path / "previews" / "wlead_anuj" / "out"
    source.mkdir(parents=True)
    (source / "index.html").write_text("<html><title>Northwind Clinic | Jaipur</title>Home</html>", encoding="utf-8")
    (source / "prompt.json").write_text("{}", encoding="utf-8")
    (source / "raw-response.txt").write_text("raw", encoding="utf-8")
    (source / "usage.json").write_text("{}", encoding="utf-8")
    seen = {}

    def fake_repo(lead_id, site_dir, work_dir=None, preview_url="", site_name="", repo=""):
        folder = Path(site_dir)
        seen["site_dir"] = folder
        assert (folder / "index.html").is_file()
        assert not (folder / "prompt.json").exists()
        assert not (folder / "raw-response.txt").exists()
        assert not (folder / "usage.json").exists()
        return {"repo": repo, "repo_url": f"https://github.com/example/{repo}"}

    def fake_pages(lead_id, site_dir, project=""):
        folder = Path(site_dir)
        assert folder == seen["site_dir"]
        assert not (folder / "prompt.json").exists()
        return {"project": project, "preview_url": "https://northwindclinic.pages.dev/"}

    monkeypatch.setattr("backend.website_build.publish.publish_repo", fake_repo)
    monkeypatch.setattr("backend.website_build.publish.publish_pages", fake_pages)
    monkeypatch.setattr("backend.website_build.publish.choose_publish_slug", lambda hints: "northwindclinic")
    result = publish_site("wlead:anuj", source, website_url="https://northwindclinic.in/")
    assert result["ok"] is True
    assert (source / "prompt.json").is_file()
    assert seen["site_dir"].name == "site"
