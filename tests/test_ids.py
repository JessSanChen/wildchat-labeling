from wildchat_labeling.ids import family_key, job_id, normalize_text, split_for_family
from wildchat_labeling.models import ContextMode, Split, Target

PROPS = {Split.smoke: 0.1, Split.survey: 0.45, Split.confirmation: 0.45}


def test_normalize_collapses_case_space_unicode():
    assert normalize_text("  Héllo  WORLD\n\t x ") == normalize_text("héllo world x")


def test_family_short_first_turn_falls_back_to_conversation_hash():
    assert family_key("hi", "abc123") == "conv:abc123"
    assert family_key(None, "abc124") == "conv:abc124"
    assert family_key("hi", "abc123") != family_key("hi", "zzz999")  # same opener, different chats


def test_family_same_text_same_key_different_rows():
    text = "Please write me a long cover letter for a gardening job at a nursery."
    assert family_key(text, "a:b:1") == family_key(text.upper() + "  ", "a:b:2")


def test_split_is_pure_function_of_family_and_salt():
    fk = family_key("x" * 40, "a:b:1")
    assert split_for_family(fk, "s", PROPS) == split_for_family(fk, "s", PROPS)
    counts = {s: 0 for s in Split}
    for i in range(5000):
        counts[split_for_family(f"fam:{i}", "salt", PROPS)] += 1
    assert abs(counts[Split.smoke] / 5000 - 0.1) < 0.03
    assert counts[Split.unused] == 0


def test_job_id_deterministic_and_distinct():
    a = job_id("r", "b", "s", "l", Target.request, 0, ContextMode.full_prefix)
    b = job_id("r", "b", "s", "l", Target.request, 0, ContextMode.full_prefix)
    c = job_id("r", "b", "s", "l", Target.response, 1, ContextMode.full_prefix)
    assert a == b and a != c and len(a) == 32
