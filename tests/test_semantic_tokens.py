# SPDX-License-Identifier: GPL-3.0-or-later

from rexx_lsp import analysis


def _decode(data):
    result = []
    line = character = 0
    for index in range(0, len(data), 5):
        delta_line, delta_character, length, token_type, modifiers = data[index:index + 5]
        line += delta_line
        character = character + delta_character if delta_line == 0 else delta_character
        result.append((line, character, length, token_type, modifiers))
    return result


def test_semantic_tokens_classify_document_symbols_and_syntax(parse):
    source = (
        "::routine helper\n"
        "  use arg value\n"
        "  /* note */\n"
        "  say length(value) 'hello'\n"
        "  return value + 42\n"
    )
    tree = parse(source)
    data = analysis.semantic_tokens(tree, source)
    tokens = _decode(data)
    names = analysis.SEMANTIC_TOKEN_TYPES
    by_name = {name: index for index, name in enumerate(names)}

    assert data and len(data) % 5 == 0
    assert any(token[3] == by_name["function"] and token[4] & 1 for token in tokens)
    assert sum(token[3] == by_name["function"] for token in tokens) >= 2
    assert any(token[3] == by_name["keyword"] for token in tokens)
    assert any(token[3] == by_name["string"] for token in tokens)
    assert any(token[3] == by_name["number"] for token in tokens)
    assert any(token[3] == by_name["comment"] for token in tokens)
    assert any(token[3] == by_name["variable"] for token in tokens)


def test_semantic_tokens_are_sorted_and_delta_encoded(parse):
    source = "say 'x'\nreturn 10\n"
    data = analysis.semantic_tokens(parse(source), source)
    tokens = _decode(data)

    assert len(data) % 5 == 0
    assert tokens == sorted(tokens, key=lambda token: (token[0], token[1], token[2]))
    assert all(token[2] > 0 for token in tokens)
