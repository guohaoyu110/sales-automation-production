"""manual_search over the synthetic manuals in mock_data/manuals (TF-IDF)."""

from pathlib import Path

import pytest

from src.tools.manuals import MANUAL_DIR, SYNTHETIC_LABEL, ManualIndex, manual_search
from src.tools.schemas import ManualSearchInput

MANUAL_FILES = sorted(Path(MANUAL_DIR).glob("*.md"))


@pytest.fixture(scope="module")
def index() -> ManualIndex:
    return ManualIndex.from_dir(MANUAL_DIR)


def test_all_four_manuals_are_labelled_as_synthetic():
    assert len(MANUAL_FILES) == 4
    for path in MANUAL_FILES:
        assert SYNTHETIC_LABEL in path.read_text(encoding="utf-8"), path.name


def test_hits_carry_document_section_snippet_and_label(index):
    output = manual_search(ManualSearchInput(query="刹车油管 加长", top_k=2), index)
    assert output.hits
    for hit in output.hits:
        assert hit.document
        assert hit.section
        assert hit.snippet
        assert hit.source_label == SYNTHETIC_LABEL


@pytest.mark.parametrize(
    ("query", "expected_document"),
    [
        ("4寸 升高 传动轴 双万向节", "Jeep Wrangler YJ 4 寸升高套件安装手册"),
        ("LS3 散热器 转接水管", "FJ60 LS3 V8 换装冷却系统手册"),
        ("2.3T EcoBoost 排气", "Mustang 全段排气系统安装手册"),
    ],
)
def test_top_hit_is_the_manual_about_the_query(index, query, expected_document):
    output = manual_search(ManualSearchInput(query=query), index)
    assert output.hits[0].document == expected_document


def test_top_k_limits_the_number_of_hits(index):
    assert len(manual_search(ManualSearchInput(query="安装", top_k=1), index).hits) == 1


def test_query_without_indexed_terms_returns_no_hits(index):
    assert manual_search(ManualSearchInput(query="量子计算机"), index).hits == []


def test_index_rejects_a_manual_without_the_synthetic_label(tmp_path):
    (tmp_path / "real.md").write_text("# 原厂手册\n\n## 安装\n\n正文\n", encoding="utf-8")
    with pytest.raises(ValueError, match=SYNTHETIC_LABEL):
        ManualIndex.from_dir(tmp_path)
