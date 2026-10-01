import pytest

from app.parsers import parse_text
from app.parsers.base import ParseError
from app.parsers.url import fetch_url_text


@pytest.fixture
def fake_trafilatura(monkeypatch):
    """把 trafilatura 换掉。测试里绝不发真实网络请求。"""
    import app.parsers.url as module

    class Fake:
        def __init__(self, downloaded, extracted):
            self.downloaded = downloaded
            self.extracted = extracted
            self.extract_kwargs: dict = {}

        def fetch_url(self, url, **kwargs):
            if isinstance(self.downloaded, Exception):
                raise self.downloaded
            return self.downloaded

        def extract(self, downloaded, **kwargs):
            self.extract_kwargs = kwargs
            return self.extracted

    def _install(downloaded, extracted):
        fake = Fake(downloaded, extracted)
        monkeypatch.setattr(module, "trafilatura", fake)
        return fake

    return _install


def test_returns_markdown_text(fake_trafilatura):
    fake_trafilatura("<html/>", "# 标题\n\n正文")
    assert fetch_url_text("https://example.com/a") == "# 标题\n\n正文"


def test_requests_markdown_output_so_headings_survive(fake_trafilatura):
    fake = fake_trafilatura("<html/>", "# 标题\n\n正文")
    fetch_url_text("https://example.com/a")
    # 不要求 markdown 输出的话，标题结构会在这一步丢掉，
    # 引用就只能显示文件名而显示不出章节
    assert fake.extract_kwargs["output_format"] == "markdown"


def test_output_feeds_straight_into_the_text_parser(fake_trafilatura):
    fake_trafilatura("<html/>", "# 手册\n\n## 3.2 配置\n\n正文")
    blocks = parse_text(fetch_url_text("https://example.com/a").encode())
    assert blocks[-1].heading_path == "手册 / 3.2 配置"


def test_unreachable_url_raises_a_human_message(fake_trafilatura):
    fake_trafilatura(None, None)
    with pytest.raises(ParseError, match="抓取"):
        fetch_url_text("https://example.com/gone")


def test_empty_extraction_raises_a_human_message(fake_trafilatura):
    fake_trafilatura("<html/>", "   ")
    with pytest.raises(ParseError, match="正文"):
        fetch_url_text("https://example.com/a")


def test_network_exception_is_wrapped(fake_trafilatura):
    fake_trafilatura(TimeoutError("timed out"), None)
    with pytest.raises(ParseError, match="抓取"):
        fetch_url_text("https://example.com/a")
