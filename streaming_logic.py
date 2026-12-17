"""Small, dependency-free rules for streaming captions."""


def common_prefix(left: str, right: str) -> str:
    end = 0
    for first, second in zip(left, right):
        if first != second:
            break
        end += 1
    return left[:end]


def should_enqueue_prefix(previous: str, candidate: str) -> bool:
    return (
        len(candidate) >= 5
        and len(candidate) > len(previous)
        and candidate.startswith(previous)
    )


def is_new_translation(last_key, generation: int, utterance_id: int, text: str) -> bool:
    return bool(text.strip()) and (generation, utterance_id, text) != last_key
