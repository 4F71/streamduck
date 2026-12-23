from streamduck.alignment import align, mark


def test_words_are_tagged_and_special_characters_survive():
    assert mark("you & <I>") == '<w i="0">you</w> <w i="1">&amp;</w> <w i="2">&lt;I&gt;</w>'


def test_words_with_different_endings_match_by_stem():
    """Turkish carries grammar in its endings, so it is the hardest case."""
    marked = '<w i="0">bakamadım</w> <w i="1">sana</w> <w i="2">gözüne</w>'
    assert align("couldn't you eye", "Gözlerine bakamıyordum", marked) == [1, -1, 0]


def test_capital_i_and_punctuation_do_not_break_the_match():
    assert align("human", "İnsanlardan, uzak", '<w i="0">insan</w>') == [0]
    assert align("light", "ISIK var", '<w i="0">ısık</w>') == [0]


def test_short_words_match_only_when_identical():
    assert align("this and", "Buz ve", '<w i="0">bu</w> <w i="1">ve</w>') == [-1, 1]


def test_repeated_word_matches_the_nearest_one():
    marked = '<w i="0">sen</w> <w i="1">ve</w> <w i="2">sen</w>'
    assert align("you and you", "sen ve sen", marked) == [0, 1, 2]


def test_malformed_reply_returns_no_matches():
    assert align("a b", "one two", 'x <w i="9">one</w>') == [-1, -1]
