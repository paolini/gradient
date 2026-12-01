import random
from collections import Counter

from gradient.exams import ExerciseCopy, answer_key, balanced_choices, generate_layouts


def variant(options, correct):
    return {"text": "Domanda", "options": [f"r{index}" for index in range(options)], "correct": correct}


EXERCISES = [
    ExerciseCopy("a", [variant(4, 0), variant(4, 2), variant(4, 3)], False),
    ExerciseCopy("b", [variant(3, 1)], False),
    ExerciseCopy("c", [variant(5, 4), variant(2, 0)], True),
]


def test_layouts_are_valid_permutations():
    layouts = generate_layouts(EXERCISES, 60, random.Random(1))
    assert len(layouts) == 60
    by_id = {exercise.id: exercise for exercise in EXERCISES}
    for layout in layouts:
        assert sorted(item["exercise"] for item in layout) == ["a", "b", "c"]
        for item in layout:
            options = by_id[item["exercise"]].variants[item["variant"]]["options"]
            assert sorted(item["options"]) == list(range(len(options)))


def test_fixed_options_keep_written_order():
    for layout in generate_layouts(EXERCISES, 30, random.Random(2)):
        fixed = next(item for item in layout if item["exercise"] == "c")
        assert fixed["options"] == sorted(fixed["options"])


def test_order_and_answers_are_shuffled():
    layouts = generate_layouts(EXERCISES, 60, random.Random(3))
    assert len({tuple(item["exercise"] for item in layout) for layout in layouts}) > 1
    first = [next(item["options"] for item in layout if item["exercise"] == "a") for layout in layouts]
    assert len({tuple(options) for options in first}) > 1


def test_variants_are_balanced():
    layouts = generate_layouts(EXERCISES, 10, random.Random(4))
    counts = Counter(next(item["variant"] for item in layout if item["exercise"] == "a") for layout in layouts)
    assert sorted(counts.values()) == [3, 3, 4]
    assert sorted(balanced_choices(7, 7, random.Random(5))) == list(range(7))


def test_answer_key_follows_permutation():
    by_id = {exercise.id: exercise for exercise in EXERCISES}
    layout = [
        {"exercise": "b", "variant": 0, "options": [2, 1, 0]},     # corretta 1 → B
        {"exercise": "a", "variant": 1, "options": [2, 0, 3, 1]},  # corretta 2 → A
        {"exercise": "c", "variant": 0, "options": [0, 1, 2, 3, 4]},  # corretta 4 → E
    ]
    assert answer_key(layout, by_id) == "BAE"
    for layout in generate_layouts(EXERCISES, 20, random.Random(6)):
        key = answer_key(layout, by_id)
        for letter, item in zip(key, layout):
            chosen = item["options"]["ABCDEFGHIJ".index(letter)]
            assert chosen == by_id[item["exercise"]].variants[item["variant"]]["correct"]
