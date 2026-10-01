from app.parsers.base import Block
from app.services.chunking import chunk_blocks, count_tokens


def test_short_section_becomes_one_chunk():
    blocks = [Block(text="很短的一段正文。", heading_path="手册")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) == 1
    assert drafts[0].content == "很短的一段正文。"
    assert drafts[0].chunk_index == 0
    assert drafts[0].heading_path == "手册"


def test_chunk_index_is_continuous_across_sections():
    blocks = [
        Block(text="第一节内容。", heading_path="一"),
        Block(text="第二节内容。", heading_path="二"),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)
    assert [d.chunk_index for d in drafts] == [0, 1]


def test_long_section_is_split_and_every_piece_keeps_the_heading():
    long_text = "这是一句话。" * 300  # 约 1800 字，必然超过 800
    blocks = [Block(text=long_text, heading_path="手册 / 3.2 配置")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) > 1
    assert all(d.heading_path == "手册 / 3.2 配置" for d in drafts)
    assert [d.chunk_index for d in drafts] == list(range(len(drafts)))


def test_chinese_sentence_is_not_cut_in_the_middle():
    # 三句等长的话，chunk_size 刚好卡在第二句中间。
    # 分隔符表里有中文句号，切口应该落在句号之后
    text = "第一句话在这里结束。" * 10 + "第二句话在这里结束。" * 10
    blocks = [Block(text=text)]
    drafts = chunk_blocks(blocks, chunk_size=100, chunk_overlap=0)

    assert len(drafts) > 1
    # 每一片（除最后一片）都应以中文句末标点收尾，而不是被硬切
    for draft in drafts[:-1]:
        assert draft.content.endswith("。"), draft.content[-20:]


def test_adjacent_blocks_with_same_heading_and_page_are_merged_first():
    blocks = [
        Block(text="上半句，", heading_path="一", page_no=1),
        Block(text="下半句。", heading_path="一", page_no=1),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) == 1
    assert "上半句" in drafts[0].content and "下半句" in drafts[0].content


def test_blocks_on_different_pages_are_not_merged():
    # 跨页合并会让整节都挂上起始页的页码，引用就指错了地方
    blocks = [
        Block(text="第一页的话。", heading_path="", page_no=1),
        Block(text="第二页的话。", heading_path="", page_no=2),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert [d.page_no for d in drafts] == [1, 2]


def test_empty_and_whitespace_blocks_are_dropped():
    blocks = [Block(text="  "), Block(text="正文。"), Block(text="\n\n")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)
    assert [d.content for d in drafts] == ["正文。"]


def test_heading_path_is_none_when_absent():
    drafts = chunk_blocks([Block(text="正文。")], chunk_size=800, chunk_overlap=120)
    assert drafts[0].heading_path is None


def test_count_tokens_counts_chinese_by_character_and_latin_by_word():
    assert count_tokens("你好世界") >= 4
    assert count_tokens("hello world foo") >= 3
    assert count_tokens("") == 1
