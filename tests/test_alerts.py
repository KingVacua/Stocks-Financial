from apollyon_trader import alerts


def test_no_url_returns_false():
    assert alerts.send_alert("info", "x", url="") is False


def test_post_success(monkeypatch):
    class R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda *a, **k: R())
    assert alerts.send_alert("info", "x", url="http://example.test") is True


def test_failure_never_raises(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    assert alerts.send_alert("critical", "x", url="http://example.test") is False
