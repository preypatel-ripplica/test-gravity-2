from backend.tg.routes import social


def test_broken_fb_config_id_is_ignored(monkeypatch):
    monkeypatch.setenv("PLUG_META_FB_CONFIG_ID", "1936459587337465")
    assert social._fb_config_id() == ""


def test_custom_fb_config_id_is_kept(monkeypatch):
    monkeypatch.setenv("PLUG_META_FB_CONFIG_ID", "9999999999999999")
    assert social._fb_config_id() == "9999999999999999"


def test_facebook_publish_error_detects_read_engagement():
    detail = social._facebook_publish_error_detail(
        '{"error":{"message":"(#200) The permission(s) pages_read_engagement are not available."}}',
        page_id="1476018595593099",
    )
    assert "pages_read_engagement" in detail
    assert "reconnect" in detail.lower()


def test_facebook_granted_permissions_parses_statuses():
    granted = social._facebook_granted_permissions(
        {
            "data": [
                {"permission": "pages_manage_posts", "status": "granted"},
                {"permission": "pages_read_engagement", "status": "declined"},
                {"permission": "pages_show_list", "status": "granted"},
            ]
        }
    )
    assert granted == {"pages_manage_posts", "pages_show_list"}
