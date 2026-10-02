from app.services.think_filter import ThinkStripper, strip_think


def _feed_all(chunks: list[str]) -> str:
    stripper = ThinkStripper()
    return "".join(stripper.feed(chunk) for chunk in chunks) + stripper.flush()


def test_plain_answer_passes_straight_through():
    # 最危险的失败模式：没有 <think> 时必须立刻放行，
    # 否则所有正常回答都会被吞掉、用户看到一片空白
    assert _feed_all(["你好", "，世界"]) == "你好，世界"


def test_strips_a_complete_think_block():
    assert _feed_all(["<think>我在想</think>答案"]) == "答案"


def test_strips_think_split_across_events():
    # <think> 被切在两个事件之间——不能等全文拼完再正则
    assert _feed_all(["<thi", "nk>内心", "独白</thi", "nk>正文"]) == "正文"


def test_handles_a_think_block_split_one_character_at_a_time():
    payload = "<think>独白</think>正文"
    assert _feed_all(list(payload)) == "正文"


def test_handles_closing_tag_split_one_character_at_a_time():
    payload = "<think>独白</think>正文"
    # 只把收尾标签逐字切开
    assert _feed_all(["<think>独白", "</", "t", "h", "i", "n", "k", ">", "正文"]) == "正文"


def test_multiple_think_blocks_are_all_stripped():
    assert _feed_all(["<think>一</think>甲<think>二</think>乙"]) == "甲乙"


def test_stream_that_ends_inside_a_think_block_emits_nothing():
    # 上游被截断，只剩半个思考——不能把内心独白当答案吐出去
    assert _feed_all(["<think>还没想完"]) == ""


def test_leading_whitespace_after_a_think_block_is_trimmed():
    assert _feed_all(["<think>独白</think>\n\n答案"]) == "答案"


def test_answer_without_think_keeps_its_leading_whitespace():
    # 没有 think 块时不该动用户的正文
    assert _feed_all(["  缩进的内容"]) == "  缩进的内容"


def test_stripped_any_flag():
    assert ThinkStripper().stripped_any is False
    stripper = ThinkStripper()
    stripper.feed("<think>x</think>答案")
    assert stripper.stripped_any is True


def test_flush_is_idempotent_and_safe_after_a_complete_stream():
    stripper = ThinkStripper()
    assert stripper.feed("答案") == "答案"
    assert stripper.flush() == ""
    assert stripper.flush() == ""


def test_partial_opening_tag_is_held_then_released_when_it_is_not_think():
    # 输入以 "<thi" 结尾，不能立刻放行（可能变成 <think>），
    # 但下一个事件证明它不是 think 时，必须原样吐出来
    assert _feed_all(["<thi", "s is not a tag"]) == "<this is not a tag"


def test_flush_releases_a_held_partial_tag_prefix():
    # 流在半个开标签处断掉。没有下一个事件来证明它不是标签，
    # 那它就是正文——flush() 不能把它吞掉
    assert _feed_all(["答案 3 <"]) == "答案 3 <"


def test_empty_delta_is_a_no_op():
    stripper = ThinkStripper()
    assert stripper.feed("") == ""
    assert stripper.feed("答案") == "答案"
    assert stripper.flush() == ""


def test_strip_think_one_shot_matches_the_streaming_version():
    assert strip_think("<think>独白</think>正文") == "正文"
    assert strip_think("没有思考过程") == "没有思考过程"
