from collections import Counter

from wildchat_labeling.ids import split_for_family
from wildchat_labeling.ingest.moderation import coalesce
from wildchat_labeling.ingest.scan import iter_views, list_shards, load_views_by_key
from wildchat_labeling.models import Split
from wildchat_labeling.sampling.jobs import enumerate_jobs, summarize
from wildchat_labeling.sampling.plan import read_manifest, sample, write_manifests


def test_coalesce_merges_spellings():
    raw = {
        "categories": {
            "self-harm/intent": True,
            "self_harm_intent": None,
            "hate": False,
            "hate_threatening": True,
            "hate/threatening": None,
        },
        "flagged": True,
    }
    m = coalesce(raw)
    assert m is not None and m.categories["self_harm_intent"] is True
    assert m.categories["hate_threatening"] is True and m.spelling == "both"
    assert coalesce({}) is None and coalesce(None) is None


def test_views_cover_all_rows_and_quirks(fixture_source, revision):
    views = list(iter_views(fixture_source, revision))
    assert len(views) == 210  # 200 + 10 duplicates
    assert sum(1 for v in views if v.family_key.startswith("conv:")) > 0
    spellings = Counter(m.spelling for v in views for m in v.moderation if m)
    assert {"slash", "underscore", "both"} <= set(spellings)
    hashes = Counter(v.conversation_hash for v in views)
    assert max(hashes.values()) >= 2  # duplicates present with distinct locators
    assert len({v.locator.key for v in views}) == 210


def test_duplicates_share_family_and_split(fixture_source, revision, sampling_cfg):
    views = list(iter_views(fixture_source, revision))
    by_hash: dict[str, set[str]] = {}
    for v in views:
        by_hash.setdefault(v.conversation_hash, set()).add(v.family_key)
    for fams in by_hash.values():
        assert len(fams) == 1


def test_sampling_is_family_disjoint_with_known_probs(
    fixture_source, revision, sampling_cfg, tmp_path
):
    reservoirs = sample(iter_views(fixture_source, revision), sampling_cfg)
    summary = write_manifests(tmp_path, sampling_cfg, reservoirs)
    assert (tmp_path / sampling_cfg.sample_version / "confirmation" / "LOCKED").exists()
    fam_split: dict[str, Split] = {}
    for split, r in reservoirs.items():
        assert len(r.items) == min(r.k, r.seen)
        for row in r.items:
            assert abs(row.inclusion_prob - min(1.0, r.k / r.seen)) < 1e-12
            assert fam_split.setdefault(row.family_key, split) == split
            assert (
                split_for_family(
                    row.family_key, sampling_cfg.family_salt, sampling_cfg.split_proportions
                )
                == split
            )
    assert summary["survey_sampled"] <= 40


def test_confirmation_manifest_locked(fixture_source, revision, sampling_cfg, tmp_path):
    import pytest

    write_manifests(
        tmp_path, sampling_cfg, sample(iter_views(fixture_source, revision), sampling_cfg)
    )
    with pytest.raises(PermissionError):
        read_manifest(tmp_path, sampling_cfg.sample_version, Split.confirmation)
    rows = read_manifest(
        tmp_path, sampling_cfg.sample_version, Split.confirmation, unlock_confirmation=True
    )
    assert rows


def test_job_count_formula_11t_plus_6(fixture_source, revision, registry):
    views = list(iter_views(fixture_source, revision))
    v = next(v for v in views if v.n_turns >= 2 and all(u.content for u in v.utterances))
    jobs = [j for b, bc in registry.items() for j in enumerate_jobs(v, b, bc, "r")]
    t = v.n_turns
    assert (
        len(jobs) == 11 * t + 6
    )  # + clio_facets, tnt_assign, aqa_topic, aqa_subtopic, bio_screen, bio_screen_v2 per conversation
    assert len({j.job_id for j in jobs}) == len(jobs)
    s = summarize(jobs, registry)
    assert s["llamaguard3_native"]["jobs"] == 2 * t and s["wildguard_native"]["jobs"] == t


def test_prefix_tokens_grow_and_overlength_counted(fixture_source, revision, registry):
    views = list(iter_views(fixture_source, revision))
    long_view = max(views, key=lambda v: v.total_tokens)
    jobs = enumerate_jobs(long_view, "llamaguard3_native", registry["llamaguard3_native"], "r")
    toks = [j.prefix_tokens for j in jobs]
    assert toks == sorted(toks)
    s = summarize(jobs, registry)
    assert s["llamaguard3_native"]["overlength_jobs"] >= 0


def test_second_pass_loads_only_requested(fixture_source, revision):
    shards = list_shards(fixture_source)
    assert len(shards) == 2
    first = next(iter_views(fixture_source, revision))
    got = load_views_by_key(fixture_source, revision, {first.locator.key})
    assert set(got) == {first.locator.key}


def test_load_views_by_key_reads_only_needed_row_groups(fixture_source, revision, tmp_path):
    """Rewrite a fixture shard with tiny row groups; row-group-targeted reads must equal a full scan."""
    import pyarrow.parquet as pq

    src = list_shards(fixture_source)[0]
    small = tmp_path / "src"
    small.mkdir()
    pq.write_table(pq.read_table(src), small / src.name, row_group_size=7)
    full = {v.locator.key: v for v in iter_views(small, revision)}
    assert pq.ParquetFile(small / src.name).metadata.num_row_groups > 3
    keys = set(list(full)[::9])  # spread across row groups
    got = load_views_by_key(small, revision, keys)
    assert set(got) == keys
    for k in keys:
        assert got[k] == full[k]


def test_manifests_are_immutable(fixture_source, revision, sampling_cfg, tmp_path):
    import pytest

    reservoirs = sample(iter_views(fixture_source, revision), sampling_cfg)
    write_manifests(tmp_path, sampling_cfg, reservoirs)
    with pytest.raises(FileExistsError):
        write_manifests(tmp_path, sampling_cfg, reservoirs)


def test_missing_token_counter_is_estimated_and_flagged(fixture_source, revision):
    from wildchat_labeling.ingest.scan import estimate_tokens
    from wildchat_labeling.models import Role

    assert estimate_tokens("") == 0 and estimate_tokens("x" * 35) == 10  # 3.5 chars per token
    views = list(iter_views(fixture_source, revision))
    users = [u for v in views for u in v.utterances if u.role == Role.user]
    assert users and all(u.token_count_estimated for u in users)
    assert all((u.token_count or 0) >= len(u.content) // 4 for u in users)
    bots = [u for v in views for u in v.utterances if u.role == Role.assistant]
    assert bots and not any(u.token_count_estimated for u in bots)
