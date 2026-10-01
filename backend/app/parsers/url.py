"""网页正文抓取（trafilatura）。

用 trafilatura 而不是裸 BeautifulSoup：它对正文 / 导航 / 广告的区分好得多，
直接解析 HTML 会把整个导航栏和页脚一起吃进来。

输出 **Markdown**，调用方交给 `parse_text` 处理。这样标题结构能保住，
引用里能显示到章节；也省掉第二套标题解析逻辑。
"""

import trafilatura

from app.parsers.base import ParseError

URL_FETCH_TIMEOUT = 30


def fetch_url_text(url: str) -> str:
    """抓取并提取正文，返回 Markdown。任何失败都抛 ParseError（中文人话）。"""
    try:
        downloaded = trafilatura.fetch_url(url)
    except Exception as exc:
        # 超时、DNS 失败、TLS 错误都从这里出来。具体原因对用户没意义，
        # 但会进日志，排查时看得到
        raise ParseError(f"抓取网页失败，请确认该地址可以正常访问：{exc}") from exc

    if not downloaded:
        raise ParseError("抓取网页失败，请确认该地址可以公开访问（不需要登录、未返回 403）")

    extracted = trafilatura.extract(
        downloaded,
        output_format="markdown",
        include_formatting=True,
        include_links=False,
    )
    if not extracted or not extracted.strip():
        raise ParseError("该网页没有可提取的正文内容，可能整页都是脚本渲染的")

    return extracted
