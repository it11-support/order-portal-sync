import json
import traceback

from datetime import date, datetime
from decimal import Decimal

from psycopg2.extras import Json, RealDictCursor

from jobs.base_sync import BaseSync

from .config import (
    WAREHOUSE_CODE,
    PLANNING_HORIZON_DAYS,
)

from .repository import (
    fetch_items,
    fetch_procurement_history,
)

from .production import analyze_procurement
from .service import analyze_replenishment


JOB_NAME = "REPLENISHMENT"


# ==================================================
# SERIALIZATION
# ==================================================

def json_default(value):
    if isinstance(value, Decimal):
        return float(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    raise TypeError(
        f"Unsupported JSON type: {type(value).__name__}"
    )


def to_json(value):
    return Json(
        value,
        dumps=lambda data: json.dumps(
            data,
            default=json_default,
            ensure_ascii=False,
            allow_nan=False,
        ),
    )


# ==================================================
# ITEM SELECTION
# ==================================================

def fetch_item_codes(conn):
    query = """
        SELECT I.ItemCode

        FROM OITM I

        INNER JOIN OITW W
            ON W.ItemCode = I.ItemCode

        WHERE I.InvntItem = 'Y'
          AND I.ValidFor = 'Y'
          AND I.FrozenFor = 'N'
          AND W.WhsCode = %s

        ORDER BY I.ItemCode
    """

    with conn.cursor() as cursor:
        cursor.execute(
            query,
            (WAREHOUSE_CODE,),
        )

        return [
            row[0]
            for row in cursor.fetchall()
        ]


def normalize_item_codes(item_codes):
    if not isinstance(item_codes, (list, tuple)):
        raise ValueError(
            "item_codes must be a list or tuple"
        )

    codes = list(dict.fromkeys(
        code.strip()
        for code in item_codes
        if code and code.strip()
    ))

    if not codes:
        raise ValueError(
            "item_codes cannot be empty"
        )

    return codes


# ==================================================
# POSTGRESQL POLICIES
# ==================================================

def fetch_item_policies(conn):
    query = """
        SELECT
            item_code,
            lead_time_days,
            safety_days,
            review_days,
            min_order_qty,
            order_multiple,
            procurement_override,
            notes

        FROM replenishment_policies

        WHERE warehouse_code = %s
          AND is_active = TRUE
    """

    with conn.cursor(
        cursor_factory=RealDictCursor
    ) as cursor:

        cursor.execute(
            query,
            (WAREHOUSE_CODE,),
        )

        return {
            row["item_code"]: dict(row)
            for row in cursor.fetchall()
        }


def fetch_supplier_policies(conn):
    query = """
        SELECT
            supplier_code,
            lead_time_days,
            review_days

        FROM replenishment_supplier_policies

        WHERE warehouse_code = %s
          AND is_active = TRUE
    """

    with conn.cursor(
        cursor_factory=RealDictCursor
    ) as cursor:

        cursor.execute(
            query,
            (WAREHOUSE_CODE,),
        )

        return {
            row["supplier_code"]: dict(row)
            for row in cursor.fetchall()
        }


def fetch_production_exclusions(conn):
    query = """
        SELECT doc_entry

        FROM replenishment_production_exclusions

        WHERE warehouse_code = %s
          AND is_active = TRUE
          AND verified_by IS NOT NULL
          AND verified_at <= NOW()

          AND (
              expires_at IS NULL
              OR expires_at > NOW()
          )
    """

    with conn.cursor() as cursor:

        cursor.execute(
            query,
            (WAREHOUSE_CODE,),
        )

        return [
            row[0]
            for row in cursor.fetchall()
        ]


# ==================================================
# POLICY RESOLUTION
# ==================================================

def resolve_policies(
    sap_conn,
    item_codes,
    item_policies,
    supplier_policies,
):
    policies = {}
    overrides = {}

    items = fetch_items(
        sap_conn,
        item_codes,
        WAREHOUSE_CODE,
    )

    procurement_rows = fetch_procurement_history(
        sap_conn,
        item_codes,
        WAREHOUSE_CODE,
    )

    for item_code in item_codes:
        source = item_policies.get(
            item_code,
            {},
        )

        override = source.get(
            "procurement_override"
        )

        if override:
            overrides[item_code] = override

    procurement_index = analyze_procurement(
        items=items,
        procurement_rows=procurement_rows,
        overrides=overrides,
    )

    field_mapping = {
        "lead_time_days": "leadTimeDays",
        "safety_days": "safetyDays",
        "review_days": "reviewDays",
        "min_order_qty": "minOrderQty",
        "order_multiple": "orderMultiple",
    }

    for item in items:

        item_code = item["ItemCode"]

        item_policy = item_policies.get(
            item_code,
            {},
        )

        procurement = procurement_index.get(
            item_code,
            {},
        )

        method = procurement.get(
            "effectiveProcurementMethod"
        )

        supplier_code = item.get(
            "PreferredVendor"
        )

        supplier_policy = {}

        if method == "PURCHASE":
            supplier_policy = supplier_policies.get(
                supplier_code,
                {},
            )

        policy = {}

        for db_field, policy_field in field_mapping.items():

            value = item_policy.get(db_field)

            if (
                value is None
                and db_field in (
                    "lead_time_days",
                    "review_days",
                )
            ):
                value = supplier_policy.get(
                    db_field
                )

            if value is None:
                continue

            if isinstance(value, Decimal):
                value = float(value)

            policy[policy_field] = value

        lead = policy.get("leadTimeDays")
        review = policy.get("reviewDays")

        if (
            lead is not None
            and review is not None
            and lead + review > 365
        ):
            raise ValueError(
                f"Invalid planning period: {item_code}"
            )

        if policy:
            policy["policyNotes"] = item_policy.get("notes")
            policies[item_code] = policy

    return policies, overrides


# ==================================================
# SYNC RUN
# ==================================================

def create_sync_run(conn, total_items):
    query = """
        INSERT INTO replenishment_sync_runs (
            warehouse_code,
            status,
            total_items
        )
        VALUES (%s, 'RUNNING', %s)

        RETURNING id
    """

    with conn.cursor() as cursor:

        cursor.execute(
            query,
            (
                WAREHOUSE_CODE,
                total_items,
            ),
        )

        run_id = cursor.fetchone()[0]

    conn.commit()

    return run_id


def complete_sync_run(conn, run_id, result):
    query = """
        UPDATE replenishment_sync_runs

        SET
            status = 'SUCCESS',
            processed_items = %s,
            summary = %s,
            purchase_suggestions = %s,
            material_availability = %s,
            material_requirements = %s,
            finished_at = NOW()

        WHERE id = %s
    """

    with conn.cursor() as cursor:

        cursor.execute(
            query,
            (
                len(result.get("items", [])),

                to_json(
                    result.get("summary", {})
                ),

                to_json(
                    result.get("purchaseSuggestions", {})
                ),

                to_json(
                    result.get("materialAvailability", {})
                ),

                to_json(
                    result.get("materialRequirements", {})
                ),

                run_id,
            ),
        )


def fail_sync_run(conn, run_id, error):
    query = """
        UPDATE replenishment_sync_runs

        SET
            status = 'FAILED',
            error_message = %s,
            finished_at = NOW()

        WHERE id = %s
    """

    with conn.cursor() as cursor:

        cursor.execute(
            query,
            (
                str(error),
                run_id,
            ),
        )

    conn.commit()


# ==================================================
# VALIDATE RESULT
# ==================================================

def validate_result(result, item_codes):

    expected = set(item_codes)

    items = result.get("items", [])

    actual = {
        item["itemCode"]
        for item in items
    }

    missing = expected - actual
    unexpected = actual - expected

    if missing:
        raise RuntimeError(
            f"Missing replenishment results: "
            f"{sorted(missing)}"
        )

    if unexpected:
        raise RuntimeError(
            f"Unexpected replenishment results: "
            f"{sorted(unexpected)}"
        )

    if len(items) != len(actual):
        raise RuntimeError(
            "Duplicate replenishment results"
        )

    if result.get("warehouse") != WAREHOUSE_CODE:
        raise RuntimeError(
            "Invalid result warehouse"
        )

    if not result.get("asOf"):
        raise RuntimeError(
            "Missing analysis date"
        )


# ==================================================
# TRANSFORM
# ==================================================

def transform_results(result, run_id):

    rows = []

    as_of = result["asOf"]

    for item in result.get("items", []):

        stock = item.get("stock") or {}
        coverage = item.get("coverage") or {}
        planning = item.get("planning") or {}
        procurement = item.get("procurement") or {}
        purchase = item.get("purchaseSuggestion") or {}

        effective = purchase or planning

        rows.append((
            run_id,

            item["itemCode"],
            item["itemName"],
            item.get("warehouse", WAREHOUSE_CODE),

            procurement.get(
                "effectiveProcurementMethod"
            ),

            item.get("preferredVendor"),

            stock.get("onHand"),
            stock.get("planningCommitted"),
            stock.get("planningAvailable"),
            stock.get("planningIncoming"),

            coverage.get("dailyForecast"),
            coverage.get("availableDaysOfStock"),

            purchase.get("suggestedPurchaseQty"),

            planning.get("suggestedProductionQty"),
            planning.get("feasibleProductionQty"),

            purchase.get("estimatedPurchaseValue"),

            effective.get("firstStockoutDate"),
            effective.get("daysUntilStockout"),

            effective.get("action"),
            effective.get("priority"),

            to_json(item),

            as_of,
        ))

    return rows


# ==================================================
# UPSERT
# ==================================================

UPSERT_QUERY = """
    INSERT INTO replenishment_results (
        sync_run_id,

        item_code,
        item_name,
        warehouse_code,

        procurement_method,
        supplier_code,

        on_hand,
        committed,
        available,
        incoming,

        daily_forecast,
        days_of_stock,

        suggested_purchase_qty,
        suggested_production_qty,
        feasible_production_qty,

        estimated_purchase_value,

        first_stockout_date,
        days_until_stockout,

        action,
        priority,

        analysis,
        as_of
    )
    VALUES %s

    ON CONFLICT (
        item_code,
        warehouse_code
    )

    DO UPDATE SET
        sync_run_id = EXCLUDED.sync_run_id,
        item_name = EXCLUDED.item_name,

        procurement_method =
            EXCLUDED.procurement_method,

        supplier_code =
            EXCLUDED.supplier_code,

        on_hand = EXCLUDED.on_hand,
        committed = EXCLUDED.committed,
        available = EXCLUDED.available,
        incoming = EXCLUDED.incoming,

        daily_forecast = EXCLUDED.daily_forecast,
        days_of_stock = EXCLUDED.days_of_stock,

        suggested_purchase_qty =
            EXCLUDED.suggested_purchase_qty,

        suggested_production_qty =
            EXCLUDED.suggested_production_qty,

        feasible_production_qty =
            EXCLUDED.feasible_production_qty,

        estimated_purchase_value =
            EXCLUDED.estimated_purchase_value,

        first_stockout_date =
            EXCLUDED.first_stockout_date,

        days_until_stockout =
            EXCLUDED.days_until_stockout,

        action = EXCLUDED.action,
        priority = EXCLUDED.priority,

        analysis = EXCLUDED.analysis,
        as_of = EXCLUDED.as_of,

        synced_at = NOW()
"""


# ==================================================
# MAIN SYNC
# ==================================================

def sync(item_codes=None):

    engine = BaseSync()

    sap_conn = None
    pg_conn = None

    run_id = None
    stage = "initialization"

    try:

        stage = "mssql_connect"

        print(
            f"[{JOB_NAME}] Connecting to SAP B1...",
            flush=True,
        )

        sap_conn = engine.connect_mssql(
            login_timeout=15,
            timeout=180,
        )

        stage = "postgres_connect"

        print(
            f"[{JOB_NAME}] Connecting to PostgreSQL...",
            flush=True,
        )

        pg_conn = engine.connect_postgres(
            connect_timeout=15,
        )

        # Prevent concurrent replenishment jobs.

        stage = "acquire_lock"

        with pg_conn.cursor() as cursor:

            cursor.execute(
                """
                SELECT pg_try_advisory_lock(
                    hashtext(%s)::bigint
                )
                """,
                (
                    f"replenishment:{WAREHOUSE_CODE}",
                ),
            )

            acquired = cursor.fetchone()[0]

        if not acquired:

            print(
                f"[{JOB_NAME}] Already running.",
                flush=True,
            )

            return 0

        # ==========================================
        # SELECT ITEMS
        # ==========================================

        stage = "load_items"

        full_sync = item_codes is None

        if full_sync:
            item_codes = fetch_item_codes(
                sap_conn
            )

        item_codes = normalize_item_codes(
            item_codes
        )

        print(
            f"[{JOB_NAME}] Selected "
            f"{len(item_codes)} items.",
            flush=True,
        )

        # ==========================================
        # CREATE SYNC RUN
        # ==========================================

        stage = "create_sync_run"

        run_id = create_sync_run(
            pg_conn,
            len(item_codes),
        )

        # ==========================================
        # LOAD POLICIES
        # ==========================================

        stage = "load_policies"

        item_policies = fetch_item_policies(
            pg_conn
        )

        supplier_policies = fetch_supplier_policies(
            pg_conn
        )

        exclusions = fetch_production_exclusions(
            pg_conn
        )

        pg_conn.commit()

        print(
            f"[{JOB_NAME}] "
            f"Item policies: {len(item_policies)}, "
            f"Supplier policies: {len(supplier_policies)}, "
            f"Exclusions: {len(exclusions)}",
            flush=True,
        )

        # ==========================================
        # RESOLVE POLICIES
        # ==========================================

        stage = "resolve_policies"

        policies, overrides = resolve_policies(
            sap_conn=sap_conn,
            item_codes=item_codes,
            item_policies=item_policies,
            supplier_policies=supplier_policies,
        )

        # ==========================================
        # ANALYZE
        # ==========================================

        stage = "analyze"

        print(
            f"[{JOB_NAME}] Analyzing replenishment...",
            flush=True,
        )

        result = analyze_replenishment(
            conn=sap_conn,
            item_codes=item_codes,
            warehouse=WAREHOUSE_CODE,
            policies=policies,
            procurement_overrides=overrides,
            excluded_production_doc_entries=exclusions,
            horizon_days=PLANNING_HORIZON_DAYS,
        )

        # ==========================================
        # VALIDATE
        # ==========================================

        stage = "validate"

        validate_result(
            result,
            item_codes,
        )

        # ==========================================
        # TRANSFORM
        # ==========================================

        stage = "transform"

        rows = transform_results(
            result,
            run_id,
        )

        # ==========================================
        # UPSERT
        # ==========================================

        stage = "postgres_upsert"

        print(
            f"[{JOB_NAME}] UPSERT {len(rows)} rows...",
            flush=True,
        )

        with pg_conn.cursor() as cursor:

            affected = engine.upsert_batches(
                cursor,
                UPSERT_QUERY,
                rows,
                batch_size=200,
            )

            if affected != len(rows):
                raise RuntimeError(
                    "Incomplete replenishment upsert"
                )

            # Remove obsolete results only after
            # a successful complete analysis.

            if full_sync:

                cursor.execute(
                    """
                    DELETE FROM replenishment_results

                    WHERE warehouse_code = %s
                      AND sync_run_id <> %s
                    """,
                    (
                        WAREHOUSE_CODE,
                        run_id,
                    ),
                )

        # ==========================================
        # COMPLETE
        # ==========================================

        stage = "complete_sync_run"

        complete_sync_run(
            pg_conn,
            run_id,
            result,
        )

        stage = "postgres_commit"

        pg_conn.commit()

        print(
            f"[{JOB_NAME}] Sync completed. "
            f"Run: {run_id}, "
            f"Items: {affected}",
            flush=True,
        )

        return affected

    except Exception as error:

        if pg_conn:

            pg_conn.rollback()

            if run_id is not None:

                try:

                    fail_sync_run(
                        pg_conn,
                        run_id,
                        error,
                    )

                except Exception:

                    pg_conn.rollback()
                    traceback.print_exc()

        print(
            f"[{JOB_NAME}] FAILED at stage: {stage}",
            flush=True,
        )

        traceback.print_exc()

        raise

    finally:

        if sap_conn:
            sap_conn.close()

        if pg_conn:
            pg_conn.close()