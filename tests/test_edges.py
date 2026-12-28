"""Edge cases for parsing, SQL scanning and suppression."""

from __future__ import annotations

import pytest

from dbtward.audit import audit_project, audit_tree
from dbtward.parser import InputError, collect_project_files
from dbtward.samples import sample_files
from dbtward.sql_utils import (
    extract_configs,
    extract_cte_names,
    find_hardcoded_secrets,
    find_hardcoded_tables,
    find_select_star,
    mask_sql,
    parse_suppressions,
)


def ids(files, ignore=None):
    return {x["rule"] for f in audit_tree(files, ignore)["files"] for x in f["findings"]}


BASE = {
    "dbt_project.yml": "name: shop\nprofile: shop\n",
    "models/staging/stg_orders.sql": "select id as order_id from {{ source('shop', 'orders') }}\n",
    "models/staging/schema.yml": (
        "sources:\n"
        "  - name: shop\n"
        "    description: Shop.\n"
        "    tables:\n"
        "      - name: orders\n"
        "        description: Orders.\n"
        "models:\n"
        "  - name: stg_orders\n"
        "    description: Orders.\n"
        "    columns:\n"
        "      - name: order_id\n"
        "        data_tests: [unique, not_null]\n"
    ),
}


def project(**extra):
    files = dict(BASE)
    files.update(extra)
    return files


def test_comments_and_strings_are_masked():
    sql = "select 'it''s' as a from t -- {{ ref('x') }}\n/* block\ncomment */ {# jinja #}\n"
    masked = mask_sql(sql)
    assert "ref" not in masked
    assert masked.count("\n") == sql.count("\n")
    assert mask_sql("select 'abc").startswith("select '")


def test_jinja_comment_and_block_comment_unclosed():
    assert "secret" not in mask_sql("{# secret")
    assert "secret" not in mask_sql("/* secret")
    mask_sql("{{}}")


def test_cte_variants():
    sql = mask_sql(
        "with recursive tree (id, parent) as (select 1, 0), "
        "later as not materialized (select 2 as id) "
        "select id from tree"
    )
    assert "tree" in extract_cte_names(sql)
    assert extract_cte_names(mask_sql("with x as select 1")) == set()
    assert extract_cte_names(mask_sql("with")) == set()


def test_hardcoded_table_skips_functions_and_jinja():
    sql = mask_sql(
        "select extract(day from o.created_at) from {{ ref('stg_orders') }} "
        "join analytics.payments p on true"
    )
    hits = [h.value for h in find_hardcoded_tables(sql)]
    assert "analytics.payments" in hits
    assert "o.created_at" not in hits


def test_quoted_table_and_comma_list():
    sql = mask_sql('select 1 from "raw"."orders" o, raw.customers c where 1 = 1')
    hits = [h.value for h in find_hardcoded_tables(sql)]
    assert "raw.orders" in hits
    assert "raw.customers" in hits


def test_select_star_variants():
    hits = find_select_star(mask_sql("select distinct t.*, count(*) from t"))
    assert [h.value for h in hits] == ["t.*"]


def test_config_list_and_bool():
    entries = extract_configs(
        "{{ config(materialized='incremental', unique_key=['a', 'b'], enabled=true) }}"
    )
    keys = {e.key: e.value for e in entries}
    assert keys["materialized"] == "incremental"
    assert "unique_key" in keys
    assert keys["enabled"] == "true"


def test_secret_filters():
    assert find_hardcoded_secrets("password: changeme\n", "yaml") == []
    assert find_hardcoded_secrets("password: abc\n", "yaml") == []
    assert find_hardcoded_secrets("api_key: {{ env_var('K') }}\n", "yaml") == []
    assert (
        find_hardcoded_secrets("password: longsecret  # dbtward: ignore=hardcoded-secret\n", "yaml")
        == []
    )
    assert find_hardcoded_secrets("password: get_password()\n", "yaml") == []
    hits = find_hardcoded_secrets("url: https://user:longpw@db.example.com/x\n", "yaml")
    assert hits and "URI" in hits[0].value
    assert find_hardcoded_secrets("url: https://user:{{ pw }}@db.example.com/x\n", "yaml") == []


def test_suppression_file_and_all_and_unknown():
    file_rules, _ = parse_suppressions("-- dbtward: ignore-file=select-star\nselect *\n", "sql")
    assert "select-star" in file_rules
    file_rules, _ = parse_suppressions("# dbtward: ignore=all\nmodels: []\n", "yaml")
    assert "broken-ref" in file_rules
    file_rules, line_rules = parse_suppressions("select 1\n-- dbtward: ignore=not-a-rule\n", "sql")
    assert not file_rules and not line_rules
    _, line_rules = parse_suppressions(
        "select 1\n-- dbtward: ignore=select-star\n\nselect * from t\n", "sql"
    )
    assert "select-star" in line_rules.get(4, set())


def test_file_level_suppression_applies():
    files = project(
        **{
            "models/marts/fct_star.sql": (
                "-- dbtward: ignore=select-star, missing-model-yaml\n"
                "select * from {{ ref('stg_orders') }}\n"
            )
        }
    )
    result = audit_tree(files)
    active = {x["rule"] for f in result["files"] for x in f["findings"]}
    assert "select-star" not in active
    assert "missing-model-yaml" not in active


def test_custom_paths_and_yaml_extension():
    files = {
        "dbt_project.yaml": (
            "name: shop\nprofile: shop\nmodel-paths: [transform]\nmacro-paths: [macros]\n"
        ),
        "transform/staging/stg_orders.sql": "select id from {{ source('shop', 'orders') }}\n",
        "transform/staging/schema.yaml": (
            "sources:\n  - name: shop\n    description: Shop.\n    tables:\n"
            "      - name: orders\n        description: Orders.\n"
            "models:\n  - name: stg_orders\n    description: Orders.\n    columns:\n"
            "      - name: id\n        tests: [unique, not_null]\n"
        ),
        "macros/noop.sql": "{% macro noop() %}select 1{% endmacro %}\n",
        "tests/assert_ok.sql": "select 1 from {{ ref('stg_orders') }}\n",
        "seeds/schema.yml": "seeds: []\n",
    }
    assert ids(files) == set()


def test_yaml_shape_edges():
    files = project(
        **{
            "models/odd.yml": "models: not-a-list\nsources:\n  - just-a-string\n  - name: ''\n",
            "models/list.yml": "- a\n- b\n",
            "models/empty_names.yml": (
                "models:\n  - name: ''\n  - description: no name\n"
                "sources:\n  - name: shop2\n    tables:\n      - name: ''\n      - other\n"
            ),
        }
    )
    assert "invalid-yaml" not in ids(files)


def test_incremental_from_project_config():
    files = project(
        **{
            "dbt_project.yml": (
                "name: shop\nprofile: shop\nmodels:\n  shop:\n    marts:\n"
                "      +materialized: incremental\n"
            ),
            "models/marts/fct_inc.sql": "select order_id from {{ ref('stg_orders') }}\n",
            "models/marts/schema.yml": (
                "models:\n  - name: fct_inc\n    description: Inc.\n    columns:\n"
                "      - name: order_id\n        data_tests: [unique, not_null]\n"
            ),
        }
    )
    assert "unsafe-incremental" in ids(files)


def test_materialized_table_overrides_folder():
    files = project(
        **{
            "models/marts/fct_tbl.sql": (
                "{{ config(materialized='table') }}\nselect order_id from {{ ref('stg_orders') }}\n"
            ),
            "models/marts/schema.yml": (
                "models:\n  - name: fct_tbl\n    description: T.\n    columns:\n"
                "      - name: order_id\n        data_tests: [unique, not_null]\n"
            ),
        }
    )
    assert "unsafe-incremental" not in ids(files)


def test_undeclared_source_name():
    files = project(
        **{"models/staging/stg_x.sql": "select 1 as id from {{ source('missing', 't') }}\n"}
    )
    assert "broken-source" in ids(files)


def test_model_level_unique_and_not_null():
    files = project()
    files["models/staging/schema.yml"] = (
        "sources:\n  - name: shop\n    description: Shop.\n    tables:\n"
        "      - name: orders\n        description: Orders.\n"
        "models:\n  - name: stg_orders\n    description: Orders.\n"
        "    tests:\n      - unique\n      - not_null\n"
    )
    assert "missing-pk-tests" not in ids(files)


def test_staging_external_ref_not_layer_violation():
    files = project(
        **{"models/staging/stg_ext.sql": "select 1 as id from {{ ref('pkg', 'elsewhere') }}\n"}
    )
    assert "layer-violation" not in ids(files)


def test_audit_project_reads_disk(tmp_path):
    for rel, text in sample_files("clean").items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "skip.sql").write_text("select * from a.b;\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignore me\n", encoding="utf-8")
    result = audit_project(tmp_path)
    assert all(not f["findings"] for f in result["files"])
    assert "target/skip.sql" not in collect_project_files(tmp_path)


def test_collect_errors(tmp_path):
    with pytest.raises(InputError):
        collect_project_files(tmp_path / "missing")
    f = tmp_path / "a.sql"
    f.write_text("select 1\n", encoding="utf-8")
    with pytest.raises(InputError):
        collect_project_files(f)
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "models").mkdir()
    (bad / "models" / "x.sql").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(InputError):
        collect_project_files(bad)


def test_unknown_sample():
    with pytest.raises(ValueError):
        sample_files("nope")


def test_missing_project_reports_file():
    files = dict(BASE)
    del files["dbt_project.yml"]
    paths = {f["path"] for f in audit_tree(files)["files"]}
    assert "dbt_project.yml" in paths
