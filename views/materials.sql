-- One active row per SAP reservation item. Resolve purchasing records through
-- the requisition and purchase item, never through the material code alone.
WITH active AS (SELECT load_id FROM iceberg.audit.active_load),
materials AS (
    SELECT asv_mtr_id, min(nullif(short_rus_name, '')) AS material_name
    FROM iceberg.raw.w04_core_mf_mtr JOIN active USING (load_id)
    GROUP BY asv_mtr_id
),
schedule AS (
    SELECT ebeln, ebelp, count(*) AS entries, min(try_cast(eindt AS date)) AS planned_on
    FROM iceberg.raw.w06_eket JOIN active USING (load_id)
    WHERE lower(tech_is_deleted) IN ('0', 'false')
    GROUP BY ebeln, ebelp
),
confirmation AS (
    SELECT ebeln, ebelp, count(*) AS entries,
           min(try_cast(erdat AS date)) AS confirmed_at, min(try_cast(eindt AS date)) AS confirmed_on,
           min(etens) AS confirmation_id
    FROM iceberg.raw.w06_ekes JOIN active USING (load_id)
    WHERE lower(tech_is_deleted) IN ('0', 'false') AND ebtyp = 'AB'
    GROUP BY ebeln, ebelp
),
receipts AS (
    SELECT ebeln, ebelp, count(*) AS entries, min(belnr) AS receipt_doc,
           min(matnr) AS material_code, min(werks) AS plant_code, min(lsmeh) AS unit,
           min(try_cast(budat AS date)) AS posted_on, min(try_cast(cpudt AS date)) AS recorded_on,
           min(try_cast(menge AS decimal(18,3))) AS quantity,
           count_if(bwart = '101' AND shkzg = 'S') AS receipts
    FROM iceberg.raw.w06_ekbe JOIN active USING (load_id)
    WHERE lower(tech_is_deleted) IN ('0', 'false')
    GROUP BY ebeln, ebelp
),
stock AS (
    SELECT matnr, werks, lgort, lfgja, lfmon, labst,
           row_number() OVER (PARTITION BY matnr, werks, lgort ORDER BY lfgja DESC, lfmon DESC) AS revision
    FROM iceberg.raw.w06_mard JOIN active USING (load_id)
    WHERE lower(tech_is_deleted) IN ('0', 'false') AND coalesce(lvorm, '') = ''
)
SELECT r.mandt AS client, r.werks AS plant_code, r.aufnr AS sap_order,
       r.rsnum AS reservation, r.rspos AS position, r.matnr AS material_code,
       coalesce(m.material_name, nullif(r.sgtxt, ''), r.matnr) AS material_name,
       try_cast(r.bdter AS date) AS required_on, try_cast(r.bdmng AS decimal(18,3)) AS required_qty,
       r.meins AS unit, nullif(r.lgort, '') AS warehouse,
       try_cast(a.erdat AS date) AS order_created, try_cast(q.badat AS date) AS request_created,
       q.banfn AS request_id, q.bnfpo AS request_position,
       h.ebeln AS purchase_order, p.ebelp AS purchase_position, h.lifnr AS supplier,
       try_cast(h.bedat AS date) AS purchased_on, try_cast(p.menge AS decimal(18,3)) AS ordered_qty,
       CASE WHEN s.entries = 1 THEN s.planned_on END AS planned_on,
       CASE WHEN c.entries = 1 THEN c.confirmation_id END AS confirmation_id,
       CASE WHEN c.entries = 1 THEN c.confirmed_at END AS confirmed_at,
       CASE WHEN c.entries = 1 THEN c.confirmed_on END AS confirmed_on,
       b.entries AS posting_count,
       CASE WHEN b.entries = 1 AND b.receipts = 1 AND b.material_code = r.matnr
                 AND b.plant_code = r.werks AND b.unit = r.meins
                 AND b.quantity > 0 AND b.posted_on IS NOT NULL AND b.recorded_on IS NOT NULL
            THEN b.quantity END AS receipt_qty,
       b.receipt_doc, b.posted_on, b.recorded_on,
       try_cast(t.labst AS decimal(18,3)) AS stock_qty,
       CASE WHEN t.lfgja IS NOT NULL THEN concat(t.lfgja, '-', t.lfmon) END AS stock_month
FROM iceberg.raw.w06_resb r
JOIN active ON r.load_id = active.load_id
JOIN iceberg.raw.w06_aufk a ON a.load_id = r.load_id AND a.mandt = r.mandt
     AND a.aufnr = r.aufnr AND a.werks = r.werks AND a.auart = 'PM01'
     AND lower(a.tech_is_deleted) IN ('0', 'false') AND coalesce(a.loekz, '') = ''
LEFT JOIN materials m ON m.asv_mtr_id = r.matnr
LEFT JOIN iceberg.raw.w06_eban q ON q.load_id = r.load_id AND q.mandt = r.mandt
     AND q.banfn = r.banfn AND try_cast(q.bnfpo AS integer) = try_cast(r.bnfpo AS integer)
     AND q.matnr = r.matnr AND q.werks = r.werks AND q.meins = r.meins
     AND lower(q.tech_is_deleted) IN ('0', 'false') AND coalesce(q.loekz, '') = ''
LEFT JOIN iceberg.raw.w06_ekpo p ON p.load_id = q.load_id AND p.ebeln = q.ebeln
     AND p.ebelp = q.ebelp AND p.banfn = q.banfn AND p.bnfpo = q.bnfpo
     AND p.matnr = r.matnr AND p.werks = r.werks AND p.meins = r.meins
     AND lower(p.tech_is_deleted) IN ('0', 'false') AND coalesce(p.loekz, '') = ''
LEFT JOIN iceberg.raw.w06_ekko h ON h.load_id = p.load_id AND h.ebeln = p.ebeln AND h.mandt = r.mandt
     AND lower(h.is_deleted) IN ('0', 'false') AND coalesce(h.loekz, '') = ''
LEFT JOIN schedule s ON s.ebeln = h.ebeln AND s.ebelp = p.ebelp
LEFT JOIN confirmation c ON c.ebeln = h.ebeln AND c.ebelp = p.ebelp
LEFT JOIN receipts b ON b.ebeln = h.ebeln AND b.ebelp = p.ebelp
LEFT JOIN stock t ON t.matnr = r.matnr AND t.werks = r.werks AND t.lgort = r.lgort AND t.revision = 1
WHERE lower(r.is_deleted) IN ('0', 'false') AND coalesce(r.xloek, '') = ''
