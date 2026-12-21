SET search_path=source;
SELECT count(*) AS invoices FROM invoices;
SELECT count(*) AS service_lines FROM lines;
SELECT count(*) AS payments FROM payments;
SELECT sum(qty*unit_rial*(100-discount_pct)/100) AS december_sales_rial
FROM invoices JOIN lines ON invoice_id=id
WHERE status='posted' AND issued >= DATE '2026-12-01' AND issued < DATE '2027-01-01';
