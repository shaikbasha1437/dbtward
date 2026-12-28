"""Rule behavior for dbtward."""

from __future__ import annotations

from dbtward.audit import audit_tree
from dbtward.samples import sample_files


def rules_of(files, ignore=None):
    result = audit_tree(files, ignore)
    found = []
    for f in result["files"]:
        for x in f["findings"]:
            found.append((f["path"], x["rule"], x["line"]))
    return found


def rule_ids(files, ignore=None):
    return {r for _, r, _ in rules_of(files, ignore)}


BASE = {
    "dbt_project.yml": "name: shop\nprofile: shop\n",
    "models/staging/_sources.yml": (
        "sources:\n"
        "  - name: shop\n"
        "    description: Shop database.\n"
        "    tables:\n"
        "      - name: orders\n"
        "        description: Orders.\n"
    ),
    "models/staging/stg_orders.sql": "select id as order_id from {{ source('shop', 'orders') }}\n",
    "models/staging/schema.yml": (
        "models:\n"
        "  - name: stg_orders\n"
        "    description: Orders.\n"
        "    columns:\n"
        "      - name: order_id\n"
        "        data_tests:\n"
        "          - unique\n"
        "          - not_null\n"
    ),
}


def project(**extra):
    files = dict(BASE)
    files.update(extra)
    return files


def test_clean_base_has_no_findings():
    assert rules_of(BASE) == []


def test_planted_sample_hits_every_rule():
    from dbtward.rules import RULES

    ids = rule_ids(sample_files("planted"))
    assert ids == set(RULES)


def test_clean_sample_has_no_findings():
    assert rules_of(sample_files("clean")) == []


def test_missing_project_file():
    files = dict(BASE)
    del files["dbt_project.yml"]
    assert "invalid-project-config" in rule_ids(files)


def test_project_not_mapping():
    files = project()
    files["dbt_project.yml"] = "- just a list\n"
    assert "invalid-project-config" in rule_ids(files)


def test_invalid_project_yaml():
    files = project()
    files["dbt_project.yml"] = "name: [unterminated\n"
    assert "invalid-yaml" in rule_ids(files)


def test_self_reference_cycle():
    files = project(**{"models/marts/fct_loop.sql": "select 1 from {{ ref('fct_loop') }}\n"})
    msgs = [
        x["message"]
        for f in audit_tree(files)["files"]
        for x in f["findings"]
        if x["rule"] == "ref-cycle"
    ]
    assert any("references itself" in m for m in msgs)


def test_external_package_ref_is_not_broken():
    files = project(
        **{"models/marts/fct_ext.sql": "select id from {{ ref('other_pkg', 'missing_model') }}\n"}
    )
    assert "broken-ref" not in rule_ids(files)


def test_same_package_two_arg_ref_is_checked():
    files = project(
        **{"models/marts/fct_ext.sql": "select id from {{ ref('shop', 'missing_model') }}\n"}
    )
    assert "broken-ref" in rule_ids(files)


def test_legacy_tests_key_counts_as_pk():
    files = project()
    files["models/staging/schema.yml"] = files["models/staging/schema.yml"].replace(
        "data_tests:", "tests:"
    )
    assert "missing-pk-tests" not in rule_ids(files)


def test_unique_combination_counts_as_pk():
    files = project()
    files["models/staging/schema.yml"] = (
        "models:\n"
        "  - name: stg_orders\n"
        "    description: Orders.\n"
        "    data_tests:\n"
        "      - dbt_utils.unique_combination_of_columns:\n"
        "          arguments:\n"
        "            combination_of_columns: [order_id]\n"
    )
    assert "missing-pk-tests" not in rule_ids(files)


def test_cte_name_is_not_hardcoded_table():
    files = project(
        **{
            "models/marts/fct_cte.sql": (
                "with order_rows as (select 1 as id)\nselect id from order_rows\n"
            )
        }
    )
    # A CTE cannot be schema-qualified, but a qualified name whose first part is a CTE is skipped.
    hits = [r for r in rules_of(files) if r[1] == "hardcoded-table"]
    assert hits == []


def test_commented_ref_is_ignored():
    files = project(
        **{"models/marts/fct_c.sql": "-- {{ ref('does_not_exist') }}\nselect 1 as id\n"}
    )
    assert "broken-ref" not in rule_ids(files)


def test_secret_uri_and_env_var_ok():
    files = project(
        **{
            "models/marts/fct_s.sql": (
                "-- postgresql://user:s3cretpw@db.example.com/db\nselect 1 as id\n"
            ),
            "profiles_like.yml": "password: \"{{ env_var('DB_PASSWORD') }}\"\n",
        }
    )
    ids = rule_ids(files)
    assert "hardcoded-secret" in ids


def test_env_var_password_not_flagged():
    files = project(**{"extra.yml": "password: \"{{ env_var('DB_PASSWORD') }}\"\n"})
    assert "hardcoded-secret" not in rule_ids(files)


def test_inline_sql_suppression_same_line():
    files = project(
        **{
            "models/marts/fct_star.sql": "select * from {{ ref('stg_orders') }} -- dbtward: ignore=select-star\n"
        }
    )
    result = audit_tree(files)
    active = [x["rule"] for f in result["files"] for x in f["findings"]]
    suppressed = [x["rule"] for f in result["files"] for x in f["suppressed"]]
    assert "select-star" not in active
    assert "select-star" in suppressed


def test_inline_yaml_suppression_previous_line():
    files = project()
    files["models/staging/schema.yml"] = (
        "models:\n"
        "  # dbtward: ignore=missing-model-description, missing-pk-tests\n"
        "  - name: stg_orders\n"
        "    columns:\n"
        "      - name: order_id\n"
    )
    ids = rule_ids(files)
    assert "missing-model-description" not in ids
    assert "missing-pk-tests" not in ids


def test_cli_ignore():
    files = sample_files("planted")
    assert "select-star" not in rule_ids(files, {"select-star"})


def test_incremental_with_guard_and_key_ok():
    files = project(
        **{
            "models/marts/fct_inc.sql": (
                "{{ config(materialized='incremental', unique_key='order_id') }}\n"
                "select order_id from {{ ref('stg_orders') }}\n"
                "{% if is_incremental() %}\n"
                "where order_id > 0\n"
                "{% endif %}\n"
            ),
            "models/marts/schema.yml": (
                "models:\n"
                "  - name: fct_inc\n"
                "    description: Incremental orders.\n"
                "    columns:\n"
                "      - name: order_id\n"
                "        data_tests: [unique, not_null]\n"
            ),
        }
    )
    assert "unsafe-incremental" not in rule_ids(files)


def test_order_by_with_limit_ok():
    files = project(
        **{
            "models/marts/fct_lim.sql": "select order_id from {{ ref('stg_orders') }} order by 1 limit 10\n"
        }
    )
    assert "sql-antipattern" not in rule_ids(files)


def test_staging_select_star_ok():
    assert "select-star" not in rule_ids(BASE)


def test_descriptive_mart_name_ok():
    files = project(
        **{
            "models/marts/customer_orders.sql": "select order_id from {{ ref('stg_orders') }}\n",
            "models/marts/schema.yml": (
                "models:\n"
                "  - name: customer_orders\n"
                "    description: Orders.\n"
                "    columns:\n"
                "      - name: order_id\n"
                "        tests:\n"
                "          - unique\n"
                "          - not_null\n"
            ),
        }
    )
    assert "naming-convention" not in rule_ids(files)
