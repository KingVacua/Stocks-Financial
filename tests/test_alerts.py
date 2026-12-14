from apollyon_trader import alerts
from apollyon_trader.risk import KillSwitch


class _Response:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_no_url_returns_false():
    assert alerts.send_alert("info", "x", url="") is False


def test_post_success(monkeypatch):
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda *a, **k: _Response())
    assert alerts.send_alert("info", "x", url="https://example.test") is True


def test_failure_never_raises(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    assert alerts.send_alert("critical", "x", url="https://example.test") is False


def test_bad_url_never_raises(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("must not open a connection for an unusable url")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_call)
    assert alerts.send_alert("critical", "x", url="not a url") is False


def test_file_scheme_refused(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("must not open a connection for a file url")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_call)
    assert alerts.send_alert("critical", "x", url="file:///etc/passwd") is False


def test_plain_http_to_remote_host_refused(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("must not send alert content over plain http")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_call)
    assert alerts.send_alert("info", "x", url="http://example.test/hook") is False


def test_plain_http_to_localhost_allowed(monkeypatch):
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda *a, **k: _Response())
    assert alerts.send_alert("info", "x", url="http://127.0.0.1:9000/hook") is True


def test_kill_switch_with_broken_webhook_does_not_raise(monkeypatch):
    def boom(*a, **k):
        raise ValueError("unknown url type")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    kill = KillSwitch(lambda level, event, detail: alerts.send_alert(level, event, detail,
                                                                    url="not a url"))
    kill.trip("daily loss limit")  # must not raise
    assert kill.tripped
