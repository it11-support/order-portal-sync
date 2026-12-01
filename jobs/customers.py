import psycopg2
from jobs.base_sync import BaseSync


def sync():
    sap_query = """
    SELECT 
        T0.[CardCode] AS [card_code],
        T0.[CardName] AS [card_name],
        T1.[GroupName] AS [group_name],
        T0.[CntctPrsn] AS [cntct_prsn],
        T0.[Phone1] AS [phone1],
        T0.[Cellular] AS [cellular],
        T0.[SlpCode] AS [slp_code],
        T2.[SlpName] AS [sales_name],
        T0.[Address] AS [address],
        T0.[Block] AS [block],
        T0.[City] AS [city],
        T0.[ZipCode] AS [zip_code],
        T0.[Country] AS [country],
        T3.[PymntGroup] AS [payment_term],

        T0.[ListNum] AS [price_list_num],
        T0.[ShipType] AS [ship_type],
        T4.[TrnspName] AS [trnsp_name],

        T0.[Discount] AS [discount_level],

        T0.[CreateDate] AS [join_date],
        T0.[IndustryC] AS [industry_c],

        T0.[CreditLine] AS [credit_limit],
        T0.[Balance] AS [balance],

        T0.[frozenFor] AS [frozen_for],
        T0.[frozenFrom] AS [frozen_from],
        T0.[frozenTo] AS [frozen_to],

        CASE 
            WHEN T0.[frozenFor] = 'Y'
              OR T0.[validFor] = 'N'
            THEN 'Y' 
            ELSE 'N' 
        END AS [non_active]

    FROM OCRD T0

    LEFT JOIN OCRG T1
        ON T0.[GroupCode] = T1.[GroupCode]

    LEFT JOIN OSLP T2
        ON T0.[SlpCode] = T2.[SlpCode]

    LEFT JOIN OCTG T3
        ON T0.[GroupNum] = T3.[GroupNum]
    
    LEFT JOIN OSHP T4
        ON T4.[TrnspCode] = T0.[ShipType]

    WHERE T0.[CardType] = 'C'
    """

    pg_query = """
    INSERT INTO "customers" (
        card_code,
        card_name,
        group_name,
        cntct_prsn,
        phone1,
        cellular,
        slp_code,
        sales_name,
        address,
        block,
        city,
        zip_code,
        country,
        payment_term,
        price_list,
        price_list_num,
        ship_type,
        trnsp_name,
        discount_level,
        join_date,
        industry_c,
        credit_limit,
        balance,
        frozen_for,
        frozen_from,
        frozen_to,
        non_active,
        created_at,
        updated_at
    )
    VALUES %s

    ON CONFLICT (card_code) DO UPDATE SET
        card_name = EXCLUDED.card_name,
        group_name = EXCLUDED.group_name,
        cntct_prsn = EXCLUDED.cntct_prsn,
        phone1 = EXCLUDED.phone1,
        cellular = EXCLUDED.cellular,
        slp_code = EXCLUDED.slp_code,
        sales_name = EXCLUDED.sales_name,
        address = EXCLUDED.address,
        block = EXCLUDED.block,
        city = EXCLUDED.city,
        zip_code = EXCLUDED.zip_code,
        country = EXCLUDED.country,
        payment_term = EXCLUDED.payment_term,
        price_list = EXCLUDED.price_list,
        price_list_num = EXCLUDED.price_list_num,
        ship_type = EXCLUDED.ship_type,
        trnsp_name = EXCLUDED.trnsp_name,
        discount_level = EXCLUDED.discount_level,
        join_date = EXCLUDED.join_date,
        industry_c = EXCLUDED.industry_c,
        credit_limit = EXCLUDED.credit_limit,
        balance = EXCLUDED.balance,
        frozen_for = EXCLUDED.frozen_for,
        frozen_from = EXCLUDED.frozen_from,
        frozen_to = EXCLUDED.frozen_to,
        non_active = EXCLUDED.non_active,
        updated_at = NOW()

        WHERE (
            customers.card_name,
            customers.group_name,
            customers.cntct_prsn,
            customers.phone1,
            customers.cellular,
            customers.slp_code,
            customers.sales_name,
            customers.address,
            customers.block,
            customers.city,
            customers.zip_code,
            customers.country,
            customers.payment_term,
            customers.price_list,
            customers.price_list_num,
            customers.ship_type,
            customers.trnsp_name,
            customers.discount_level,
            customers.join_date,
            customers.industry_c,
            customers.credit_limit,
            customers.balance,
            customers.frozen_for,
            customers.frozen_from,
            customers.frozen_to,
            customers.non_active
        ) IS DISTINCT FROM (
            EXCLUDED.card_name,
            EXCLUDED.group_name,
            EXCLUDED.cntct_prsn,
            EXCLUDED.phone1,
            EXCLUDED.cellular,
            EXCLUDED.slp_code,
            EXCLUDED.sales_name,
            EXCLUDED.address,
            EXCLUDED.block,
            EXCLUDED.city,
            EXCLUDED.zip_code,
            EXCLUDED.country,
            EXCLUDED.payment_term,
            EXCLUDED.price_list,
            EXCLUDED.price_list_num,
            EXCLUDED.ship_type,
            EXCLUDED.trnsp_name,
            EXCLUDED.discount_level,
            EXCLUDED.join_date,
            EXCLUDED.industry_c,
            EXCLUDED.credit_limit,
            EXCLUDED.balance,
            EXCLUDED.frozen_for,
            EXCLUDED.frozen_from,
            EXCLUDED.frozen_to,
            EXCLUDED.non_active
        );
    """

    def transform(rows):
        data = []

        for row in rows:
            price_list_num = row["price_list_num"]

            # Dipertahankan untuk kompatibilitas dengan field lama
            price_list_str = (
                str(price_list_num)
                if price_list_num is not None
                else None
            )

            # Kolom kredit nullable di Postgres tapi default-nya 0. SAP kadang
            # mengirim NULL untuk BP yang belum punya limit, jadi dinormalkan di
            # sini supaya dashboard tidak membaca NULL sebagai "tidak ada limit".
            credit_limit = (
                row["credit_limit"]
                if row["credit_limit"] is not None
                else 0
            )

            balance = (
                row["balance"]
                if row["balance"] is not None
                else 0
            )

            frozen_for = (
                row["frozen_for"]
                if row["frozen_for"] is not None
                else "N"
            )

            data.append((
                row["card_code"],
                row["card_name"],
                row["group_name"],
                row["cntct_prsn"],
                row["phone1"],
                row["cellular"],
                row["slp_code"],
                row["sales_name"],
                row["address"],
                row["block"],
                row["city"],
                row["zip_code"],
                row["country"],
                row["payment_term"],
                price_list_str,
                price_list_num,
                row["ship_type"],
                row["trnsp_name"],
                row["discount_level"],
                row["join_date"],
                row["industry_c"],
                credit_limit,
                balance,
                frozen_for,
                row["frozen_from"],
                row["frozen_to"],
                row["non_active"],
                psycopg2.extensions.AsIs("NOW()"),
                psycopg2.extensions.AsIs("NOW()")
            ))

        return data

    sync_engine = BaseSync()

    return sync_engine.execute_sync(
        "CUSTOMERS",
        sap_query,
        pg_query,
        transform
    )