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
        T0.[ListNum] AS [price_list],
        T0.[CreateDate] AS [join_date],
        T0.[IndustryC] AS [industry_c],
        CASE 
            WHEN T0.[frozenFor] = 'Y' OR T0.[validFor] = 'N' THEN 'Y' 
            ELSE 'N' 
        END AS [non_active]
    FROM OCRD T0
    LEFT JOIN OCRG T1 ON T0.[GroupCode] = T1.[GroupCode]
    LEFT JOIN OSLP T2 ON T0.[SlpCode] = T2.[SlpCode]
    LEFT JOIN OCTG T3 ON T0.[GroupNum] = T3.[GroupNum]
    WHERE T0.[CardType] = 'C'
    """
    pg_query = """
    INSERT INTO "customers" (
        card_code, card_name, group_name, cntct_prsn, phone1, cellular, 
        slp_code, sales_name, address, block, city, zip_code, country, 
        payment_term, price_list, join_date, industry_c, non_active, 
        created_at, updated_at
    ) VALUES %s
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
        industry_c = EXCLUDED.industry_c,
        non_active = EXCLUDED.non_active,
        updated_at = NOW();
    """

    def transform(rows):
        data = []
        for row in rows:
            price_list_str = str(row['price_list']) if row['price_list'] is not None else None
            
            data.append((
                row['card_code'], 
                row['card_name'], 
                row['group_name'], 
                row['cntct_prsn'],
                row['phone1'], 
                row['cellular'], 
                row['slp_code'], 
                row['sales_name'],
                row['address'], 
                row['block'], 
                row['city'], 
                row['zip_code'], 
                row['country'],
                row['payment_term'], 
                price_list_str, 
                row['join_date'], 
                row['industry_c'],
                row['non_active'],
                psycopg2.extensions.AsIs('NOW()'),
                psycopg2.extensions.AsIs('NOW()')
            ))
        return data

    sync_engine = BaseSync()
    sync_engine.execute_sync("CUSTOMERS", sap_query, pg_query, transform)
